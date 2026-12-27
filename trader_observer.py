"""Read-only public Hyperliquid research. No keys, order endpoints, portfolio or rankings as signals."""
import json
import math
import re
import time
import urllib.request
from datetime import datetime, timezone

INFO='https://api.hyperliquid.xyz/info'
LEADERBOARD='https://stats-data.hyperliquid.xyz/Mainnet/leaderboard'
ADDRESS=re.compile(r'0x[0-9a-fA-F]{40}\Z')
MAX_USERS=6


def fetch(url, payload=None, limit=2_000_000):
    data=None if payload is None else json.dumps(payload).encode('utf-8')
    request=urllib.request.Request(url,data=data,headers={'Accept':'application/json','Content-Type':'application/json',
        'User-Agent':'market-structure-research/1.0','Cache-Control':'no-cache'})
    with urllib.request.urlopen(request,timeout=12) as response:
        raw=response.read(limit+1)
    if len(raw)>limit: raise ValueError('response exceeds safety limit')
    return json.loads(raw)


def number(n):
    v=float(n)
    if not math.isfinite(v): raise ValueError('nonfinite')
    return v


def shortlist(data,limit=MAX_USERS):
    """Current relative candidates, not verified skill: 7d + 30d PnL/ROI, volume and account size."""
    rows=data['leaderboardRows']
    unique={}
    for row in rows:
        try:
            addr=row['ethAddress'].lower()
            if not ADDRESS.fullmatch(addr): continue
            w=dict(row['windowPerformances'])
            week,month=w['week'],w['month']
            av=number(row['accountValue'])
            pr,pm=number(week['pnl']),number(month['pnl'])
            rw,rm=number(week['roi']),number(month['roi'])
            vw,vm=number(week['vlm']),number(month['vlm'])
            if min(pr,pm,rw,rm)<=0 or min(vw,vm)<10000 or av<10000: continue
            unique[addr]=dict(address=addr,account_value_reported=av,week_pnl=pr,month_pnl=pm,
                              week_roi=rw,month_roi=rm,week_volume=vw,month_volume=vm)
        except (KeyError,ValueError,TypeError,AttributeError): continue
    ranked=sorted(unique.values(),key=lambda r:(min(r['week_roi'],r['month_roi']),min(r['week_pnl'],r['month_pnl']),r['address']),reverse=True)
    return ranked if limit is None else ranked[:limit]


def spot_pairs(meta):
    tokens={t['index']:t['name'] for t in meta['tokens']}
    pairs={}
    for pair in meta['universe']:
        a,b=pair['tokens']
        symbol=tokens[a]+'/'+tokens[b]
        if symbol==pair['name'] or pair['name']=='@'+str(pair['index']):
            pairs[pair['name']]=symbol
    return pairs


def fills(raw,pairs,start,end):
    if not isinstance(raw,list): raise ValueError('invalid fills response')
    seen=set(); accepted=[]; rejected=0
    for row in raw:
        try:
            coin=row['coin']
            if coin not in pairs or row['side'] not in ('B','A'): raise ValueError('not verified spot')
            t=int(row['time']); px=number(row['px']); sz=number(row['sz'])
            if not start<=t<=end or px<=0 or sz<=0: raise ValueError('invalid fill')
            key=(row['hash'],row['tid'])
            if not isinstance(key[0],str) or not key[0] or key[1] is None: raise ValueError('missing id')
            if key in seen: continue
            seen.add(key)
            accepted.append(dict(pair=pairs[coin],side='buy' if row['side']=='B' else 'sell',
                                 timestamp_ms=t,price=px,size=sz,trade_id=str(key[1]),hash=key[0]))
        except (KeyError,TypeError,ValueError,OverflowError): rejected+=1
    accepted.sort(key=lambda r:r['timestamp_ms'])
    return dict(spot_fills=accepted[-30:],spot_count=len(accepted),nonspot_or_invalid=rejected,
                truncated=len(raw)>=2000,returned_fills=len(raw),displayed_max=30)


def observe():
    now=lambda:int(time.time()*1000)
    collected=lambda:datetime.now(timezone.utc).isoformat()
    end=now(); start=end-12*3600*1000
    result=dict(execution_eligible=False,mode='context_only',leaderboard_source=LEADERBOARD,info_source=INFO,
                observation_start_ms=start,observation_end_ms=end,
                caveat='leaderboard unofficial endpoint; performance may include leveraged trades; selection at collection time, not evidence of skill or replicability; spot fills only; quote currencies not EUR unless explicit')
    try:
        # Undocumented public leaderboard backend: bounded and optional.
        data=fetch(LEADERBOARD,limit=64_000_000)
        users=shortlist(data)
        result['leaderboard_read_at_utc']=collected()
        result['leaderboard_timestamp_verified']=False
        result['candidates']=users
    except (OSError,ValueError,TypeError,KeyError) as exc:
        result['leaderboard_error']=type(exc).__name__+': '+str(exc)[:160]
        return result
    try:
        pairs=spot_pairs(fetch(INFO,{'type':'spotMeta'}))
    except (OSError,ValueError,TypeError,KeyError) as exc:
        result['spot_metadata_error']=type(exc).__name__+': '+str(exc)[:160]
        return result
    result['spot_market_count']=len(pairs)
    result['observations']=[]
    for user in users:
        time.sleep(0.5)
        try:
            raw=fetch(INFO,{'type':'userFillsByTime','user':user['address'],'startTime':start,'endTime':end},limit=4_000_000)
            obs=fills(raw,pairs,start,end)
            obs['retrieved_at_utc']=collected()
            obs['recent_spot_fills_15m']=sum(f['timestamp_ms']>=end-900000 for f in obs['spot_fills']) if obs['spot_count']<=30 and not obs['truncated'] else None
        except (OSError,ValueError,TypeError,KeyError) as exc:
            obs={'error':type(exc).__name__+': '+str(exc)[:160]}
        result['observations'].append(dict(address=user['address'],**obs))
    return result
