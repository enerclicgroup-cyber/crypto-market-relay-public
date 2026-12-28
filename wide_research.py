"""Bulk public spot screening and rotating large-account observation. No execution."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
import math
import re
import time
import urllib.error
import relay
import scan
import trader_observer as traders
from common import C, stamp

WATCHLIST=200
PER_MINUTE=8  # Worst documented weight: 8*(20+2000/20)=960 < 1200/minute.
PRIORITY=3
FOCUS=24
FOCUS_POOL=100
FOCUS_WINDOW=5
CACHE_SECONDS=3600
DEADLINE=stamp(C['deadline']).timestamp() if C['deadline'] else float('inf')
BULK={
    'bitstamp':'https://www.bitstamp.net/api/v2/ticker/',
    'kraken':'https://api.kraken.com/0/public/Ticker',
    'okx':'https://www.okx.com/api/v5/market/tickers?instType=SPOT',
    'gate':'https://api.gateio.ws/api/v4/spot/tickers',
}
KRAKEN_PAIRS='https://api.kraken.com/0/public/AssetPairs'
EXTRA_META={'okx':'https://www.okx.com/api/v5/public/instruments?instType=SPOT',
            'gate':'https://api.gateio.ws/api/v4/spot/currency_pairs'}
LEVERED_LABEL=re.compile(r'(?:[235][LS]|BULL|BEAR|UP|DOWN)$',re.I)


def setup(d):
    d.executescript("""
    CREATE TABLE IF NOT EXISTS wide_cache(key TEXT PRIMARY KEY, t REAL, value TEXT);
    CREATE TABLE IF NOT EXISTS wide_quotes(slot INTEGER, source TEXT, pair TEXT, last REAL,
        spread REAL, quote_volume REAL, event_time REAL, timing TEXT, change REAL,
        PRIMARY KEY(slot,source,pair));
    CREATE TABLE IF NOT EXISTS wide_cycles(slot INTEGER PRIMARY KEY, detail TEXT);
    CREATE TABLE IF NOT EXISTS trader_polls(address TEXT PRIMARY KEY, end_ms INTEGER, checked_ms INTEGER);
    CREATE TABLE IF NOT EXISTS trader_fills(address TEXT, hash TEXT, tid TEXT, timestamp_ms INTEGER,
        pair TEXT, side TEXT, price REAL, size REAL, PRIMARY KEY(address,hash,tid));
    CREATE INDEX IF NOT EXISTS trader_fills_time ON trader_fills(timestamp_ms);
    CREATE TABLE IF NOT EXISTS trader_cycles(slot INTEGER PRIMARY KEY, detail TEXT);
    """)


def js(obj):
    return json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':'))


def cache_get(d,key,at,max_age=CACHE_SECONDS):
    r=d.execute('SELECT t,value FROM wide_cache WHERE key=?',(key,)).fetchone()
    if r and 0<=at-r[0]<max_age: return json.loads(r[1])
    return None


def cache_age(d,key,at):
    r=d.execute('SELECT t FROM wide_cache WHERE key=?',(key,)).fetchone()
    return at-r[0] if r else None


def cache_set(d,key,value,at):
    with d: d.execute('INSERT OR REPLACE INTO wide_cache VALUES(?,?,?)',(key,at,js(value)))


def number(n):
    v=float(n)
    if not math.isfinite(v): raise ValueError('bad number')
    return v


def normalized(source,pair,last,bid,ask,volume,event_time,at,change):
    base,quote=pair.split('/')
    if not base or not quote or base==quote: raise ValueError('pair')
    last,bid,ask,volume,change=map(number,(last,bid,ask,volume,change))
    if not (last>0 and 0<bid<ask and volume>0): raise ValueError('bad ticker')
    if event_time is None: timing='exchange_tick_time_unavailable'
    else:
        event_time=number(event_time)
        timing='dated_snapshot' if 0<=at-event_time<=90 else 'stale_or_future_snapshot'
    return dict(source=source,pair=pair,base=base,quote=quote,last=last,spread=(ask-bid)/bid,
                quote_volume=volume,event_time=event_time,timing=timing,change=change,
                execution_eligible=False)


def parse_bitstamp(data,at):
    if not isinstance(data,list): raise ValueError('invalid Bitstamp ticker array')
    out=[]; rejects=0
    for r in data:
        try:
            if r.get('market_type')!='SPOT': raise ValueError('not verified spot')
            pair=r.get('market') or r['pair']
            last=number(r['last'])
            volume=number(r['volume'])*number(r['vwap'])
            out.append(normalized('bitstamp',pair,last,r['bid'],r['ask'],volume,r['timestamp'],at,r['percent_change_24']))
        except (ValueError,TypeError,KeyError,AttributeError): rejects+=1
    return out,rejects


def kraken_result(data):
    if data['error']: raise ValueError('Kraken returned an error')
    return data['result']


def parse_kraken(data,meta,at):
    out=[]; rejects=0
    for key,r in kraken_result(data).items():
        try:
            p=meta[key]
            if key.endswith('.d') or p.get('status')!='online' or p.get('aclass_base')!='currency' or p.get('aclass_quote')!='currency':
                raise ValueError('not verified online cash pair')
            base,quote=p['wsname'].split('/')
            pair=scan.RENAMES.get(base,base)+'/'+quote
            last=number(r['c'][0]); volume=number(r['v'][1])*number(r['p'][1])
            change=(last/number(r['o'])-1)*100
            out.append(normalized('kraken',pair,last,r['b'][0],r['a'][0],volume,None,at,change))
        except (ValueError,TypeError,KeyError,IndexError,ZeroDivisionError): rejects+=1
    return out,rejects


def plain_asset(base):
    # Conservative name filter for leveraged tokens. These third-party markets
    # are context only; ticker labels do not certify instrument identity.
    return bool(base and not LEVERED_LABEL.search(base))


def metadata(source, data):
    if source=='okx':
        if data.get('code')!='0': raise ValueError('OKX metadata error')
        return {r['instId']:(r['baseCcy'],r['quoteCcy']) for r in data['data']
                if r.get('instType')=='SPOT' and r.get('state')=='live'
                and plain_asset(r.get('baseCcy',''))}
    if source=='gate':
        if not isinstance(data,list): raise ValueError('Gate metadata error')
        return {r['id']:(r['base'],r['quote']) for r in data if r.get('trade_status')=='tradable'
                and r.get('type')=='normal' and plain_asset(r.get('base',''))}
    raise ValueError('unknown source')


def parse_extra(source, data, meta, at):
    if source=='okx':
        if data.get('code')!='0': raise ValueError('OKX ticker error')
        seq=data['data']
    elif source=='gate':
        if not isinstance(data,list): raise ValueError('Gate ticker error')
        seq=data
    else: raise ValueError('unknown source')
    out=[]; rejects=0
    for r in seq:
        try:
            if source=='okx':
                if r.get('instType')!='SPOT': raise ValueError('not spot')
                base,quote=meta[r['instId']]
                change=(number(r['last'])/number(r['open24h'])-1)*100
                # OKX ts is the snapshot generation time, not the last fill.
                out.append(normalized(source,base+'/'+quote,r['last'],r['bidPx'],r['askPx'],
                    r['volCcy24h'],number(r['ts'])/1000,at,change))
            else:
                base,quote=meta[r['currency_pair']]
                # Gate's bulk ticker lacks a per-instrument event timestamp.
                out.append(normalized(source,base+'/'+quote,r['last'],r['highest_bid'],r['lowest_ask'],
                    r['quote_volume'],None,at,r['change_percentage']))
        except (ValueError,TypeError,KeyError,IndexError,ZeroDivisionError): rejects+=1
    return out,rejects


def get_extra_meta(d,source,at):
    key=source+'_spot_pairs'
    m=cache_get(d,key,at)
    if m is not None: return m,None
    if cache_get(d,key+'_backoff',at,300):
        return None,'metadata cooldown'
    try:
        m=metadata(source,get(EXTRA_META[source]))
        if not m: raise ValueError('empty verified metadata')
        cache_set(d,key,m,time.time())
        return m,None
    except (OSError,ValueError,TypeError,KeyError) as exc:
        cache_set(d,key+'_backoff',True,time.time())
        return None,type(exc).__name__+': '+str(exc)[:100]


def get(url):
    r=relay.fetch(url)
    if r.get('cache_age') is not None and number(r['cache_age'])>60: raise ValueError('cached response')
    return r['data']


def get_meta(d,at):
    meta=cache_get(d,'kraken_pairs',at)
    if meta is not None: return meta,None
    try:
        meta=kraken_result(get(KRAKEN_PAIRS))
        cache_set(d,'kraken_pairs',meta,time.time())
        return meta,None
    except (OSError,ValueError,TypeError,KeyError) as exc:
        # Metadata not quotes. A bounded old metadata snapshot may be used for context only.
        old=cache_get(d,'kraken_pairs',at,6*CACHE_SECONDS)
        return old,type(exc).__name__+': '+str(exc)[:100]


def fetch_bulk(item):
    source,url=item
    try: return source,get(url),None
    except (OSError,ValueError,TypeError,KeyError) as exc: return source,None,type(exc).__name__+': '+str(exc)[:100]


def rank_focus(rows, base=('BTC','ETH','SOL')):
    """Rank eligible distinct EUR assets; fixed reference assets retain their diagnostic slots."""
    best={}
    for r in rows:
        a=r['base']
        if (r['quote']!='EUR' or a in scan.STABLES or a in scan.WRAPPED or not a.isalnum()
            or r['spread']>C['maxSpread'] or r['quote_volume']<C['capital']*C['volumeFactor']
            or r['timing']=='stale_or_future_snapshot' or r['change']>25): continue
        move=r.get('observed_change_pct')
        rank=(abs(move) if move is not None else 0, math.log1p(r['quote_volume']))
        if a not in best or rank>best[a][0]: best[a]=(rank,r)
    ordered=sorted(best,key=lambda a:best[a][0],reverse=True)
    fixed=list(dict.fromkeys(base))
    return list(dict.fromkeys(fixed+ordered))


def choose_focus(rows, base=('BTC','ETH','SOL'),slot=0,roster=None):
    """Three references + rotating disjoint batches of 21; never more than 24 requests.
    A frozen 100-name roster covers all names in five executed slots if still eligible.
    """
    eligible=rank_focus(rows,base)
    fixed=list(dict.fromkeys(base))[:FOCUS]
    active=set(eligible)
    roster=(eligible[:FOCUS_POOL] if roster is None else roster)
    others=[a for a in roster if a not in fixed]
    n=FOCUS-len(fixed)
    phase=(slot//60)%FOCUS_WINDOW
    # Preserve slot assignment even when an asset fails fresh screening.
    group=others[phase*n:(phase+1)*n]
    return list(dict.fromkeys(fixed+[a for a in group+others if a in active]))[:FOCUS]


def rotating_focus(d,rows,slot):
    block=slot//(60*FOCUS_WINDOW)
    ranked=rank_focus(rows)
    previous=d.execute("SELECT value FROM wide_cache WHERE key='focus_roster_v2'").fetchone()
    saved=json.loads(previous[0]) if previous else {}
    if saved.get('block')!=block:
        saved={'block':block,'roster':ranked[:FOCUS_POOL]}
        cache_set(d,'focus_roster_v2',saved,slot)
    roster=saved['roster']
    return choose_focus(rows,slot=slot,roster=roster),len(roster)


def focus_coverage(d,at):
    """Count actual attempts and valid candle data from completed cycles, not scheduled slots."""
    slot=int(at//60)*60
    attempted,valid=set(),set()
    rows=d.execute('SELECT detail FROM cycles WHERE t BETWEEN ? AND ?',(slot-60*(FOCUS_WINDOW-1),slot))
    cycles=0
    for (detail,) in rows:
        cycles+=1
        for pair,item in json.loads(detail).items():
            attempted.add(pair)
            if 'signal' in item: valid.add(pair)
    return dict(window_minutes=FOCUS_WINDOW,completed_cycles=cycles,distinct_attempted=len(attempted),
                distinct_with_data=len(valid),pool_target=FOCUS_POOL,per_cycle_cap=FOCUS)



def market_sweep(d):
    at=time.time(); slot=int(at//60)*60
    if at>=DEADLINE: return {'status':'deadline'},[]
    meta,meta_error=get_meta(d,at)
    if time.time()>=DEADLINE: return {'status':'deadline'},[]
    rows=[]; sources={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for source,data,err in pool.map(fetch_bulk,BULK.items()):
            if err: sources[source]={'error':err}; continue
            try:
                now=time.time()
                if source=='bitstamp':
                    found,rejected=parse_bitstamp(data,now)
                elif source=='kraken':
                    if meta is None: raise ValueError('market metadata unavailable')
                    found,rejected=parse_kraken(data,meta,now)
                else:
                    extra,meta_issue=get_extra_meta(d,source,now)
                    if extra is None: raise ValueError(meta_issue or 'metadata unavailable')
                    found,rejected=parse_extra(source,data,extra,time.time())
                sources[source]={'accepted':len(found),'rejected':rejected,
                                 'timing':dict(Counter(r['timing'] for r in found))}
                rows.extend(found)
            except (ValueError,TypeError,KeyError) as exc:
                sources[source]={'error':str(exc)[:150]}
    if time.time()>=DEADLINE: return {'status':'deadline'},[]
    previous={(s,p):(last,event,timing) for s,p,last,event,timing in d.execute(
        'SELECT source,pair,last,event_time,timing FROM wide_quotes WHERE slot=?',(slot-60,))}
    unique={}
    for r in rows:
        key=(r['source'],r['pair'])
        if key in unique: continue
        unique[key]=r
        old=previous.get(key)
        # Snapshot-to-snapshot movement, not an actual timestamped 1m return for Kraken.
        # Avoid stale or repeated Bitstamp timestamps; no invented return on a missing slot.
        if old and r['timing']!='stale_or_future_snapshot' and old[2]!='stale_or_future_snapshot':
            if r['event_time'] is None or (old[1] is not None and 0<r['event_time']-old[1]<=90):
                r['observed_change_pct']=(r['last']/old[0]-1)*100
    rows=list(unique.values())
    # Minute candles and depth still use the already supported EUR venues.
    # Wider snapshot universes remain strictly context, not executable.
    baseline=[r for r in rows if r['source'] in ('bitstamp','kraken')]
    focus,roster_size=rotating_focus(d,baseline,slot)
    base_count=len(baseline)
    base_unique=len({r['pair'] for r in baseline})
    summary=dict(status='context_only',execution_eligible=False,slot_utc=dt.datetime.fromtimestamp(slot,dt.timezone.utc).isoformat(),
                 venue_pairs=len(rows),unique_pairs=len({r['pair'] for r in rows}),unique_assets=len({r['base'] for r in rows}),
                 baseline_venue_pairs=base_count,baseline_unique_pairs=base_unique,
                 breadth_multiple=round(len(rows)/base_count,2) if base_count else None,
                 unique_label_multiple=round(len({r['pair'] for r in rows})/base_unique,2) if base_unique else None,
                 focused_target=FOCUS,focused_pool_target=FOCUS_POOL,focused_roster_size=roster_size,
                 eur_pairs=sum(r['quote']=='EUR' for r in rows),dated_snapshots=sum(r['timing']=='dated_snapshot' for r in rows),
                 minute_comparisons=sum('observed_change_pct' in r for r in rows),sources=sources,
                 kraken_metadata_age_seconds=cache_age(d,'kraken_pairs',time.time()),metadata_error=meta_error,
                 focus=focus)
    with d:
        d.executemany('INSERT OR IGNORE INTO wide_quotes VALUES(?,?,?,?,?,?,?,?,?)',
          [(slot,r['source'],r['pair'],r['last'],r['spread'],r['quote_volume'],r['event_time'],r['timing'],r.get('observed_change_pct')) for r in rows])
        # Hundreds/thousands of instruments: keep detailed snapshots rolling two hours.
        d.execute('DELETE FROM wide_quotes WHERE slot<?',(slot-7200,))
        d.execute('INSERT OR REPLACE INTO wide_cycles VALUES(?,?)',(slot,js(summary)))
        d.execute('DELETE FROM wide_cycles WHERE slot<?',(slot-14*86400,))
    return summary,focus


def ranked_watchlist(data):
    """Three lenses: consistent reported PnL, ROI, and account size. No skill inference."""
    all_rows=traders.shortlist(data,limit=None)
    ranks=[sorted(all_rows,key=lambda x:min(x['week_pnl'],x['month_pnl']),reverse=True),
           sorted(all_rows,key=lambda x:min(x['week_roi'],x['month_roi']),reverse=True),
           sorted(all_rows,key=lambda x:x['account_value_reported'],reverse=True)]
    seen={}
    for i in range(len(all_rows)):
        for group in ranks:
            row=group[i]
            seen.setdefault(row['address'],row)
            if len(seen)>=WATCHLIST: return list(seen.values()),len(all_rows)
    return list(seen.values()),len(all_rows)


def rotate(watch,slot):
    top=watch[:PRIORITY]; others=watch[PRIORITY:]
    n=min(PER_MINUTE-PRIORITY,len(others))
    return top+[others[(slot//60*(PER_MINUTE-PRIORITY)+i)%len(others)] for i in range(n)] if others else top


def trader_setup(d,at):
    watch=cache_get(d,'watchlist_v2',at); meta=cache_get(d,'spot_meta',at)
    errors={}
    if watch is None and not cache_get(d,'watchlist_retry_backoff',at,300):
        try:
            if time.time()>=DEADLINE: raise ValueError('deadline')
            data=traders.fetch(traders.LEADERBOARD,limit=64_000_000)
            selection,total=ranked_watchlist(data)
            watch={'users':selection,'eligible_count':total,'leaderboard_rows':len(data['leaderboardRows'])}
            cache_set(d,'watchlist_v2',watch,time.time())
        except (OSError,ValueError,TypeError,KeyError) as exc:
            errors['leaderboard']=type(exc).__name__+': '+str(exc)[:110]
            cache_set(d,'watchlist_retry_backoff',True,time.time())
    if meta is None and not cache_get(d,'spot_meta_retry_backoff',at,300):
        try:
            if time.time()>=DEADLINE: raise ValueError('deadline')
            meta=traders.spot_pairs(traders.fetch(traders.INFO,{'type':'spotMeta'}))
            cache_set(d,'spot_meta',meta,time.time())
        except (OSError,ValueError,TypeError,KeyError,IndexError) as exc:
            errors['spot_meta']=type(exc).__name__+': '+str(exc)[:110]
            cache_set(d,'spot_meta_retry_backoff',True,time.time())
    return watch,meta,errors


def poll_one(task):
    addr,pairs,start,end=task
    try:
        if time.time()>=DEADLINE: raise ValueError('deadline')
        raw=traders.fetch(traders.INFO,{'type':'userFillsByTime','user':addr,'startTime':start,'endTime':end},limit=4_000_000)
        # Existing parser normalizes verified spot only and truncates displayed results.
        # Persist only the returned normalized sample, flag any incomplete history.
        obs=traders.fills(raw,pairs,start,end)
        obs['sample_truncated']=obs['spot_count']>len(obs['spot_fills'])
        return addr,obs,None
    except (OSError,ValueError,TypeError,KeyError) as exc: return addr,None,type(exc).__name__+': '+str(exc)[:110]


def spot_consensus(d, users, end_ms, two_sided=False):
    """Recent public spot fill samples, no copy. Match ticker only as a research lead."""
    watch={u['address'] for u in users}
    if not watch: return []
    by={}
    for address,pair,side,size in d.execute(
            'SELECT address,pair,side,size FROM trader_fills WHERE timestamp_ms BETWEEN ? AND ?',
            (end_ms-900000,end_ms)):
        if address not in watch or side not in ('buy','sell'): continue
        base,sep,quote=pair.partition('/')
        if not sep or not base or base in scan.STABLES|scan.WRAPPED or not quote: continue
        balances=by.setdefault(base,{})
        balances[address]=balances.get(address,0)+(size if side=='buy' else -size)
    at=end_ms/1000
    leads=[]
    for base,balances in by.items():
        buyers=sum(v>0 for v in balances.values())
        sellers=sum(v<0 for v in balances.values())
        if (buyers+sellers<2 if two_sided else buyers<2 or sellers): continue
        # The EUR ticker must have a dated, liquid spot snapshot, not inferred FX.
        for source,pair,last,spread,volume,event_time in d.execute(
                "SELECT source,pair,last,spread,quote_volume,event_time FROM wide_quotes "
                "WHERE pair=? AND timing='dated_snapshot' AND event_time BETWEEN ? AND ? "
                "ORDER BY event_time DESC, source", (base+'/EUR',at-90,at)):
            if (last>0 and 0<=spread<=C['maxSpread']
                    and volume>=C['capital']*C['volumeFactor']):
                leads.append(dict(symbol=base,distinct_net_buyers=buyers,distinct_net_sellers=sellers,
                    direction='buy_bias' if buyers>sellers else 'sell_bias' if sellers>buyers else 'mixed',
                    source=source,eur_pair=pair,quote_timestamp=event_time,
                    status='research_lead_ticker_match_only',execution_eligible=False,
                    caveat='Wallets may be related; sampled spot fills; token identity, live depth, costs and independent signal still required.'))
                break
    return sorted(leads,key=lambda x:(-x['distinct_net_buyers'],x['symbol']))


def trader_sweep(d):
    at=time.time(); slot=int(at//60)*60
    if at>=DEADLINE: return {'status':'deadline'}
    # Do not repeat a quota-consuming batch in one minute after a restart.
    previous=d.execute('SELECT detail FROM trader_cycles WHERE slot=?',(slot,)).fetchone()
    if previous: return json.loads(previous[0])
    with d: d.execute('INSERT INTO trader_cycles VALUES(?,?)',(slot,js({'status':'reserved_no_replay'})))
    # Honor a rate-limit response with a five-minute local pause; no immediate retry.
    if cache_get(d,'trader_rate_limit',at,300):
        summary={'status':'rate_limit_cooldown'}
        with d: d.execute('UPDATE trader_cycles SET detail=? WHERE slot=?',(js(summary),slot))
        return summary
    watch,meta,errors=trader_setup(d,at)
    if not watch or not meta or time.time()>=DEADLINE:
        summary={'status':'no_valid_leaderboard_or_metadata','errors':errors}
        if any('429' in s or '418' in s for s in errors.values()): cache_set(d,'trader_rate_limit',True,time.time())
    else:
        end=int(time.time()*1000); selected=rotate(watch['users'],slot)
        tasks=[]
        for r in selected:
            addr=r['address']
            previous=d.execute('SELECT end_ms FROM trader_polls WHERE address=?',(addr,)).fetchone()
            # At most 30 minutes per request, including the first observation.
            start=max(end-1_800_000,previous[0]+1 if previous else end-1_800_000)
            if start<=end: tasks.append((addr,meta,start,end))
        results=[]
        with ThreadPoolExecutor(max_workers=PER_MINUTE) as pool:
            for addr,obs,err in pool.map(poll_one,tasks):
                if err:
                    results.append({'address':addr,'error':err})
                    if '429' in err or '418' in err: cache_set(d,'trader_rate_limit',True,time.time())
                    continue
                fills=obs.pop('spot_fills')
                with d:
                    d.executemany('INSERT OR IGNORE INTO trader_fills VALUES(?,?,?,?,?,?,?,?)',
                        [(addr,f['hash'],f['trade_id'],f['timestamp_ms'],f['pair'],f['side'],f['price'],f['size']) for f in fills])
                    # An incomplete sample is explicitly labeled, not repaired retroactively.
                    d.execute('INSERT OR REPLACE INTO trader_polls VALUES(?,?,?)',(addr,end,int(time.time()*1000)))
                results.append(dict(address=addr,**obs,recent_spot_sample=sum(f['timestamp_ms']>=end-900000 for f in fills)))
        summary=dict(status='context_only',execution_eligible=False,leaderboard_timestamp_verified=False,
                     leaderboard_rows=watch['leaderboard_rows'],eligible_ranked=watch['eligible_count'],
                     watchlist_size=len(watch['users']),requested=len(tasks),successful=sum('error' not in r for r in results),
                     spot_fills_seen=sum(r.get('spot_count',0) for r in results),
                     spot_fills_sampled=sum(min(r.get('spot_count',0),r.get('displayed_max',0)) for r in results),
                     observation_end_ms=end,results=results,errors=errors,
                     spot_consensus=spot_consensus(d,watch['users'],int(time.time()*1000)),
                     spot_flow=spot_consensus(d,watch['users'],int(time.time()*1000),two_sided=True),
                     caveat='Reported account PnL includes derivatives; spot-fill samples only, no copy trading or signal.')
    with d:
        d.execute('UPDATE trader_cycles SET detail=? WHERE slot=?',(js(summary),slot))
        d.execute('DELETE FROM trader_cycles WHERE slot<?',(slot-14*86400,))
        d.execute('DELETE FROM trader_fills WHERE timestamp_ms<?',((slot-14*86400)*1000,))
    return summary
