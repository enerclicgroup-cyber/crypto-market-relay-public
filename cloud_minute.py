"""Bounded GitHub-hosted market research; reuse the local collector, never execute.
Public issue contains only aggregate coverage and verified closed-candle observations.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import tempfile
import subprocess
import time

import candle_patterns
import cloud_context as ctx
import collector_presence
import local_minute as local
import wide_research as wide
from common import publish, dump

UTC=dt.timezone.utc
MAX_CYCLES=5
MAX_SECONDS=260
META_LIMIT=2_000_000
# Only public instrument metadata and public trader watchlist. No local SQLite,
# account credentials, prices, fills, portfolio, or cached trade signals.
CACHE_KEYS={'kraken_pairs','okx_spot_pairs','gate_spot_pairs','watchlist_v2','spot_meta',
            'okx_spot_pairs_backoff','gate_spot_pairs_backoff','watchlist_retry_backoff',
            'spot_meta_retry_backoff','trader_rate_limit','focus_roster_v2'}


def restore(d,path,at):
    try:
        if path.stat().st_size> META_LIMIT: return False
        rows=json.loads(path.read_text())
        if not isinstance(rows,list): return False
        with d:
            for k,t,v in rows:
                if k not in CACHE_KEYS or not isinstance(t,(int,float)) or not 0<=at-t<=3600:
                    continue
                value=json.loads(v)
                if not isinstance(value,(dict,list,bool)): continue
                d.execute('INSERT OR REPLACE INTO wide_cache VALUES(?,?,?)',(k,t,v))
        return True
    except (OSError,ValueError,TypeError,AttributeError): return False


def save(d,path,at):
    rows=[(k,t,v) for k,t,v in d.execute('SELECT key,t,value FROM wide_cache')
          if k in CACHE_KEYS and 0<=at-t<=3600]
    content=dump(rows)
    if len(content.encode())<=META_LIMIT:
        publish({path:content})


def patterns(d,source,pair,end):
    rows=list(reversed(d.execute('SELECT t,o,h,l,c,v FROM bars WHERE source=? AND pair=? AND t<? ORDER BY t DESC LIMIT 25',
                                 (source,pair,end)).fetchall()))
    if len(rows)<25: return []
    candles=dict(zip(('t','o','h','l','c','v'),map(list,zip(*rows))))
    candles['last_end']=end
    try:
        return sorted(k for k,v in candle_patterns.describe(candles,step=60)['flags'].items() if v)
    except (ValueError,TypeError,KeyError): return []


def single(d, local_active=False):
    breadth,focus=wide.market_sweep(d)
    if breadth.get('status')=='deadline': return None
    r=local.cycle(d,False,focus or local.ASSETS)
    if r['status']=='deadline': return None
    # The Mac already polls the same public traders when its heartbeat is fresh.
    # Cloud still cross-checks market prices independently; skip duplicate trader polls.
    traders={'status':'local_collector_active'} if local_active else wide.trader_sweep(d)
    signals=[]
    for pair,m in r['markets'].items():
        if 'signal' not in m: continue
        s=m['signal']; symbol=pair.split('/')[0]
        if not re.fullmatch(r'[A-Z0-9]{1,20}',symbol): continue
        signals.append(dict(symbol=symbol,source=m['source'],candle_end=s['last_closed_end'],
                            volume_ratio=s['volume_ratio'],change_5m_pct=s['change_5m_pct'],
                            change_59m_pct=s['change_59m_pct'],candidate=s['candidate'],
                            flags=patterns(d,m['source'],pair,s['last_closed_end'])))
    return dict(slot=int(dt.datetime.fromisoformat(r['at_utc']).timestamp()//60)*60,
                breadth=breadth,attempted=list(r['markets']),signals=signals,
                watchlist=traders.get('watchlist_size',0),
                trader_ok={row['address'] for row in traders.get('results',[]) if 'error' not in row},
                trader_checks=traders.get('successful',0),
                trader_status=traders.get('status','unknown'),leads=traders.get('spot_flow',traders.get('spot_consensus',[])))


def summarize(run_id,cycles,start,end,mode,errors):
    recent=[c for c in cycles if int(end//60)*60-240<=c['slot']<=int(end//60)*60]
    latest={}
    for c in recent:
        for s in c['signals']:
            if s['symbol'] not in latest or s['candle_end']>latest[s['symbol']]['candle_end']:
                latest[s['symbol']]=s
    leads={}
    for c in recent:
        for lead in c.get('leads',[]):
            if (lead.get('execution_eligible') is False and
                0<=end-lead['quote_timestamp']<=90):
                leads[lead['symbol']]={k:lead[k] for k in ('symbol','distinct_net_buyers',
                    'distinct_net_sellers','source','eur_pair','quote_timestamp')}
    attempted={p for c in recent for p in c['attempted']}
    checked={x for c in recent for x in c['trader_ok']}
    last=cycles[-1] if cycles else {}
    breadth=last.get('breadth',{})
    cov=dict(completed_cycles=len(recent),distinct_attempted=len(attempted),
             distinct_with_data=len(latest),venue_pairs=breadth.get('venue_pairs',0),
             dated_snapshots=breadth.get('dated_snapshots',0),watchlist=max((c['watchlist'] for c in recent),default=0),
             trader_checks_successful=sum(c['trader_checks'] for c in recent),
             distinct_traders_checked=len(checked))
    return dict(schema=ctx.SCHEMA,execution_eligible=False,run_id=str(run_id),
                status='no_valid_data' if not latest else 'partial' if errors else 'observed',
                started_at_utc=dt.datetime.fromtimestamp(start,UTC).isoformat(),
                completed_at_utc=dt.datetime.fromtimestamp(end,UTC).isoformat(),
                last_slot_utc=last.get('slot',int(end//60)*60),coverage=cov,
                focus_target=wide.FOCUS_POOL,local_mode=mode,
                trader_status=last.get('trader_status','not_observed'),
                sources={k:dict(accepted=v.get('accepted',0),available='error' not in v)
                         for k,v in breadth.get('sources',{}).items()},
                errors=errors,signals=list(latest.values()),trader_leads=list(leads.values())[:20])


def run(d,run_id,count,mode,previous_slot=None):
    start=time.time(); began=time.monotonic(); cycles=[]; errors=[]; slots=set()
    if previous_slot is not None: slots.add(previous_slot)
    while len(cycles)+len(errors)<count and time.monotonic()-began<MAX_SECONDS and time.time()<local.DEADLINE:
        slot=int(time.time()//60)*60
        if slot in slots:
            delay=slot+60-time.time()+1
            if time.monotonic()-began+delay>=MAX_SECONDS: break
            time.sleep(max(0,delay)); continue
        slots.add(slot)
        try:
            result=single(d,mode=='local_plus_cloud')
            if result is None: break
            cycles.append(result)
            slots.add(result['slot'])
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,IndexError) as exc:
            errors.append(type(exc).__name__)
        if len(cycles)+len(errors)<count:
            delay=60-time.time()%60+1
            if time.monotonic()-began+delay>=MAX_SECONDS: break
            time.sleep(delay)
    return summarize(run_id,cycles,start,time.time(),mode,errors)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cycles',type=int,choices=range(1,MAX_CYCLES+1),default=1)
    parser.add_argument('--metadata-cache',type=Path)
    parser.add_argument('--publish',action='store_true')
    a=parser.parse_args()
    if time.time()>=local.DEADLINE: return 0
    run_id=os.getenv('GITHUB_RUN_ID','0')
    mode='cloud_only'; previous_slot=None; previous_backoff=None
    if a.publish:
        if (os.getenv('GITHUB_ACTIONS')!='true' or not re.fullmatch(r'[1-9][0-9]*',run_id)
            or os.getenv('GITHUB_REPOSITORY')!=collector_presence.REPO or os.getenv('GITHUB_REF')!='refs/heads/main'):
            parser.error('publication restricted to main of authorized repository')
        try:
            local_issue=ctx.api(collector_presence.ISSUE)
            presence=collector_presence.classify(local_issue,time.time())
            if presence['mode']=='local_plus_cloud' and presence['age_seconds']<=300:
                local_packet=json.loads(local_issue['body'].split('```json\n',1)[1].split('\n```',1)[0])
                # If local research has lost its trader source, try cloud fallback.
                mode='local_plus_cloud' if int(local_packet.get('traders_checked',0))>0 else 'local_present_traders_unverified'
        except (OSError,RuntimeError,ValueError,TypeError,KeyError,IndexError,subprocess.TimeoutExpired): pass
        try:
            previous=ctx.parse(ctx.api(ctx.ISSUE),dt.datetime.now(UTC))
            previous_slot=previous.get('last_slot_utc')
            previous_backoff=previous.get('trader_rate_limit_at')
        except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired): pass
    with tempfile.TemporaryDirectory() as directory:
        d=local.db_connect(Path(directory)/'research.sqlite3')
        try:
            wide.setup(d)
            if a.metadata_cache: restore(d,a.metadata_cache,time.time())
            if previous_backoff is not None and 0<=time.time()-previous_backoff<300:
                wide.cache_set(d,'trader_rate_limit',True,previous_backoff)
            packet=run(d,run_id,a.cycles,mode,previous_slot)
            backoff=d.execute("SELECT t FROM wide_cache WHERE key='trader_rate_limit'").fetchone()
            if backoff and 0<=time.time()-backoff[0]<300:
                packet['trader_rate_limit_at']=backoff[0]
            if a.metadata_cache: save(d,a.metadata_cache,time.time())
        finally: d.close()
    print(dump(packet),flush=True)
    if a.publish:
        if time.time()>=local.DEADLINE: return 0
        # A fresh packet is not a trade; empty results are recorded as such.
        # Avoid overwriting a valid previous run if no new slot was executed.
        if packet['coverage']['completed_cycles'] or packet['errors']:
            ctx.publish(packet)
            print('Cloud research issue updated; no portfolio write.')
        else: print('No completed cycle; previous observation not refreshed.')
    return int(packet['coverage']['completed_cycles']==0)

if __name__=='__main__': raise SystemExit(main())
