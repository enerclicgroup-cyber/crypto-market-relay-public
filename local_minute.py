"""Minute market research companion, Mac/Linux. No trading, no model API."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import statistics
import subprocess
import time
from zoneinfo import ZoneInfo
import relay
import collector_presence
from common import C, stamp, publish as atomic_publish

REPO = 'enerclicgroup-cyber/crypto-market-relay-public'
PR = 11  # Dedicated draft, never merged.
VERSION = 'LOCAL-MINUTE-V1'
ASSETS = ('BTC', 'ETH', 'SOL')
MAX_AGE = 90
COOLDOWN = 30 * 60
MAX_DAILY = 3
PARIS = ZoneInfo('Europe/Paris')
DEFAULT_DIR = Path.home() / 'Library' / 'Application Support' / 'MarketMinuteRelay'
DEADLINE = stamp(C['deadline']).timestamp() if C['deadline'] else float('inf')


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def finite(v):
    x = float(v)
    if not math.isfinite(x):
        raise ValueError('non-finite value')
    return x


def bars(raw, source, at):
    """Only time-aligned, complete OHLCV minutes. No stale or gap-filled window."""
    if source == 'bitstamp':
        seq = raw['data']['ohlc']
        seq = [[r[k] for k in ('timestamp','open','high','low','close','volume')] for r in seq]
    elif source == 'kraken':
        seq = [r[:5]+[r[6]] for r in relay.kraken_data(raw)]
    else:
        raise ValueError('unknown source')
    result = []
    for r in seq:
        t = finite(r[0])
        if t % 60: raise ValueError('unaligned minute')
        if t + 60 > at: continue
        o,h,l,c,v = map(finite,r[1:])
        if not (0 < l <= min(o,c) <= max(o,c) <= h and v >= 0):
            raise ValueError('invalid OHLCV')
        result.append((int(t),o,h,l,c,v))
    result.sort()
    result = result[-60:]
    if len(result) != 60 or any(b[0]-a[0]!=60 for a,b in zip(result,result[1:])):
        raise ValueError('missing or duplicate minute data')
    if not 0 <= at-(result[-1][0]+60) <= MAX_AGE:
        raise ValueError('stale candle')
    return result


def detect(rows):
    """Fixed experimental anomaly filter, not an investment recommendation."""
    last=rows[-1]
    reference=rows[-21:-1]
    volume=statistics.median(r[5] for r in reference)
    gain5=last[4]/rows[-6][4]-1
    gain59=last[4]/rows[0][4]-1
    level=max(r[2] for r in reference)
    ratio=last[5]/volume if volume>0 else 0
    return dict(candidate=bool(last[4]>level and ratio>=2 and gain5>=.003 and gain59>0),
                last_closed_open=last[0],last_closed_end=last[0]+60,close=last[4],
                breakout_level=level,volume_ratio=ratio,change_5m_pct=gain5*100,
                change_59m_pct=gain59*100,volume=last[5])


def series(asset):
    """One attempt at each public provider, never mix prices or bars."""
    errors={}
    for source,url in (
        ('bitstamp',f'https://www.bitstamp.net/api/v2/ohlc/{asset.lower()}eur/?step=60&limit=61&exclude_current_candle=true'),
        ('kraken',f'https://api.kraken.com/0/public/OHLC?pair={("XBT" if asset=="BTC" else asset)}EUR&interval=1&since={int(time.time())-3900}')):
        try:
            r=relay.fetch(url)
            if r.get('cache_age') is not None and finite(r['cache_age'])>60: raise ValueError('cached response')
            return source,bars(r['data'],source,time.time()),r['sha256'],errors
        except (OSError,ValueError,TypeError,KeyError,IndexError,StopIteration) as exc:
            errors[source]=type(exc).__name__+': '+str(exc)[:120]
    return None,[],None,errors


def liquidity(m, at):
    """Same venue, latest trade and two-sided depth checks. Context only."""
    if m.get('status')!='ok': raise ValueError('market unavailable')
    trade=finite(m['latest_trade_timestamp'])
    if not 0<=at-trade<=MAX_AGE: raise ValueError('stale trade')
    bid,ask=map(finite,(m['bid'],m['ask']))
    if bid<=0 or not bid<ask: raise ValueError('invalid quotes')
    spread=(ask-bid)/bid
    if spread>C['maxSpread']: raise ValueError('spread')
    mid=(bid+ask)/2
    sides={}
    for side in ('bids','asks'):
        levels=m[side]
        depth=sum(finite(x[0])*finite(x[1]) for x in levels if abs(finite(x[0])/mid-1)<=C['band'])
        if depth<C['capital']*C['depth']: raise ValueError('insufficient depth')
        sides[side]=depth
    book=m.get('book_timestamp')
    ticker=m.get('ticker_timestamp')
    if book is not None and ticker is not None:
        if any(not 0<=at-finite(t)<=MAX_AGE for t in (book,ticker)):
            raise ValueError('stale book/ticker')
        timing='dated_book_and_ticker'
    elif m['exchange']=='kraken':
        # Kraken does not provide a snapshot timestamp in this REST response.
        # Level timestamps + last trade permit a context alert, never execution.
        for side in ('bids','asks'):
            if not any(len(x)>2 and 0<=at-finite(x[2])<=MAX_AGE for x in m[side]):
                raise ValueError('no fresh book level')
        timing='level_times_only_snapshot_unverified'
    else:
        raise ValueError('book/ticker time unverified')
    return dict(bid=bid,ask=ask,spread_pct=spread*100,depth_eur=sides,
                trade_timestamp=trade,book_timestamp=book,ticker_timestamp=ticker,
                timestamp_status=timing,volume_24h_base=finite(m['volume_24h_base']))


def db_connect(path):
    d=sqlite3.connect(path)
    d.execute('PRAGMA journal_mode=WAL')
    d.executescript("""
    CREATE TABLE IF NOT EXISTS bars(source TEXT, pair TEXT, t INTEGER, o REAL, h REAL, l REAL, c REAL, v REAL,
      PRIMARY KEY(source,pair,t));
    CREATE TABLE IF NOT EXISTS cycles(t INTEGER PRIMARY KEY, detail TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY, t INTEGER, day TEXT, status TEXT, packet TEXT);
    """)
    return d


def alert_id(pair, source, end):
    return VERSION+'-'+hashlib.sha256(f'{pair}|{source}|{end}|breakout'.encode()).hexdigest()[:20]


def reserve(d, packet, at):
    """Persist before sending; ambiguous deliveries are never retried automatically."""
    day=dt.datetime.fromtimestamp(at,PARIS).date().isoformat()
    with d:
        cnt=d.execute('SELECT count(*) FROM alerts WHERE day=?',(day,)).fetchone()[0]
        last=d.execute('SELECT max(t) FROM alerts').fetchone()[0]
        if cnt>=MAX_DAILY or (last is not None and at-last<COOLDOWN): return False
        return d.execute('INSERT OR IGNORE INTO alerts VALUES(?,?,?,?,?)',
                         (packet['alert_id'],int(at),day,'reserved',encode(packet))).rowcount==1


def publish(packet):
    if not shutil.which('gh'):
        raise RuntimeError('GitHub CLI absent; run locally after configuration')
    data='LOCAL-MINUTE-V1 | observation uniquement\n\n```json\n'+encode(packet)+'\n```'
    p=subprocess.run(['gh','pr','comment',str(PR),'--repo',REPO,'--body-file','-'],
                     input=data,text=True,capture_output=True,timeout=15,
                     env={**os.environ,'GH_PROMPT_DISABLED':'1'})
    if p.returncode: raise RuntimeError('GitHub comment failed: verify gh auth status locally')
    return p.stdout.strip()


def cycle(d, send=False, assets=ASSETS):
    at=time.time()
    if at>=DEADLINE: return {'status':'deadline'}
    detail={}; candidates=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        collected=list(pool.map(series,assets))
    for asset,(source,rows,sha,errors) in zip(assets,collected):
        pair=asset+'/EUR'
        if not rows:
            detail[pair]={'status':'no_valid_data','errors':errors}; continue
        f=detect(rows)
        with d:
            d.executemany('INSERT OR IGNORE INTO bars VALUES(?,?,?,?,?,?,?,?)',
                          [(source,pair,*r) for r in rows])
        detail[pair]={'source':source,'errors':errors,'signal':f,'response_sha256':sha}
        if f['candidate']: candidates.append((f['volume_ratio'],asset,source,f,sha))
    # One candidate per observation, not an entry. Other candidates remain in local log.
    if candidates:
        _,asset,source,f,sha=max(candidates)
        pair=asset+'/EUR'
        try:
            m=relay.collect_market(source,asset)
            now=time.time()
            q=liquidity(m,now)
            if now>=DEADLINE or not 0<=now-f['last_closed_end']<=MAX_AGE:
                raise ValueError('candidate aged during collection')
            packet=dict(schema=VERSION,mode='observation_only',execution_eligible=False,
                        alert_id=alert_id(pair,source,f['last_closed_end']),pair=pair,source=source,
                        collected_at_utc=dt.datetime.fromtimestamp(now,dt.timezone.utc).isoformat(),
                        candle_response_sha256=sha,signal=f,liquidity=q,
                        note='Experimental anomaly; no order, no portfolio decision, source delay not certified.')
            detail[pair]['alert']=packet
            if send and reserve(d,packet,now):
                # Before send, check execution window again; no artificial/backdated alert.
                try:
                    if time.time()>=DEADLINE or time.time()-f['last_closed_end']>MAX_AGE:
                        raise RuntimeError('expired before dispatch')
                    link=publish(packet)
                    status='sent'
                    detail[pair]['delivery']=link
                except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
                    status='unconfirmed'
                    detail[pair]['delivery_error']=str(exc)
                with d: d.execute('UPDATE alerts SET status=? WHERE id=?',(status,packet['alert_id']))
            else: detail[pair]['delivery']='local_only' if not send else 'cooldown_daily_limit_or_duplicate'
        except (ValueError,KeyError,TypeError,IndexError) as exc:
            detail[pair]['liquidity_error']=str(exc)
    with d:
        d.execute('INSERT OR REPLACE INTO cycles VALUES(?,?)',(int(at//60)*60,encode(detail)))
        # Retain underlying research locally for 14 days; publish no private files.
        d.execute('DELETE FROM bars WHERE t<?',(at-14*86400,))
        d.execute('DELETE FROM cycles WHERE t<?',(at-14*86400,))
    return {'status':'observed','at_utc':dt.datetime.fromtimestamp(at,dt.timezone.utc).isoformat(),'markets':detail}


def auth_ready():
    try:
        if not shutil.which('gh'):
            return False
        return subprocess.run(['gh','auth','status','--hostname','github.com'],
                              capture_output=True,timeout=10,
                              env={**os.environ,'GH_PROMPT_DISABLED':'1'}).returncode==0
    except (OSError,subprocess.TimeoutExpired):
        return False


def service_health(report, auth):
    return dict(schema='local-collector-health-v1',pid=os.getpid(),
                completed_at_utc=collector_presence.iso(time.time()),
                presence=report['presence'],
                auth='available' if auth is True else 'unavailable' if auth is False else 'disabled',
                venue_pairs=report.get('breadth',{}).get('venue_pairs',0),
                focused_with_data=sum('signal' in m for m in report.get('markets',{}).values()),
                focus_coverage=report.get('focus_coverage',{}),
                traders_checked=report.get('traders',{}).get('successful',0))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--loop',action='store_true',help='observe once per minute until Ctrl-C or existing deadline')
    parser.add_argument('--focus-only',action='store_true',help='legacy 3-market diagnostic, no broad scan or traders')
    parser.add_argument('--publish',action='store_true',help='opt in to public GitHub alert comments, max 3/day')
    parser.add_argument('--no-presence',action='store_true',help='do not publish the minimal collector heartbeat')
    parser.add_argument('--directory',type=Path,default=DEFAULT_DIR)
    parser.add_argument('--service-mode',action='store_true',
                        help='write local cycle health, no full report to service logs')
    args=parser.parse_args()
    # For service use, do not stop the market research merely because the
    # optional GitHub publication channel is temporarily unavailable.
    send_enabled=False
    auth_checked=-float('inf')
    args.directory.mkdir(parents=True,exist_ok=True)
    with (args.directory/'collector.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: parser.error('collector already running')
        with db_connect(args.directory/'minute.sqlite3') as d:
            import wide_research
            wide_research.setup(d)
            presence=collector_presence.Publisher(enabled=args.loop and not args.no_presence)
            def terminate(signum, frame):
                raise KeyboardInterrupt
            signal.signal(signal.SIGTERM,terminate)
            try:
                while time.time()<DEADLINE:
                    try:
                        if args.publish and time.monotonic()-auth_checked>=300:
                            auth_checked=time.monotonic()
                            send_enabled=auth_ready()
                        if args.focus_only:
                            report=cycle(d,send_enabled)
                        else:
                            market,focus=wide_research.market_sweep(d)
                            if market.get('status')=='deadline': break
                            # Focused verification should not wait for leaderboard requests.
                            report=cycle(d,send_enabled,focus or ASSETS)
                            report['breadth']=market
                            report['focus_coverage']=wide_research.focus_coverage(d,time.time())
                            report['traders']=wide_research.trader_sweep(d)
                        report['presence']=presence.update(report)
                        if args.service_mode:
                            health=service_health(report,send_enabled if args.publish else None)
                            atomic_publish({args.directory/'collector-health.json':encode(health)})
                            print(encode(health),flush=True)
                        else:
                            report['publication_auth']='available' if send_enabled else 'unavailable' if args.publish else 'disabled'
                            print(encode(report),flush=True)
                    except KeyboardInterrupt: break
                    if not args.loop: break
                    # Skip missed slots (sleep/network delays); no catch-up/replayed signals.
                    delay=60-time.time()%60+3
                    try: time.sleep(min(delay,max(0,DEADLINE-time.time())))
                    except KeyboardInterrupt: break
            finally:
                presence.stop()


if __name__=='__main__':
    main()
