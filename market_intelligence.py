"""Offline-only market structure experiments. No live engine decisions or writes."""
import argparse
import json
import math
import time
from datetime import datetime
from pathlib import Path
from statistics import median

import backtest
import engine
import scan
from common import C, UTC, dump, stamp
from trader_observer import observe

HOUR = 3600
DAY = 86400
VERSION = 'structure-research-v1'
LIMIT = 16
VARIANTS = ('trend', 'breakout_retest', 'sweep_reclaim')


def candles(rows, step, asof):
    """Only complete, aligned, internally consistent OHLCV bars, no future input."""
    result = []
    for r in rows:
        t = float(r[0])
        if not math.isfinite(t) or t % step:
            raise ValueError('unaligned candle')
        if t + step > asof:
            continue
        o,h,l,c,v = map(float, (r[1],r[2],r[3],r[4],r[6]))
        if not all(map(math.isfinite, (o,h,l,c,v))) or not (0 < l <= min(o,c) <= max(o,c) <= h and v >= 0):
            raise ValueError('invalid OHLCV')
        result.append((int(t),o,h,l,c,v))
    result.sort()
    if not result or any(b[0]-a[0] != step for a,b in zip(result,result[1:])):
        raise ValueError('missing or duplicate candles')
    if result[-1][0] + step != int(asof//step)*step:
        raise ValueError('stale series')
    return result


def aggregate(rows, step, asof):
    """UTC-aligned 4h/day bars; never form one using an incomplete bucket."""
    groups = {}
    for r in rows:
        if r[0]+HOUR <= asof:
            groups.setdefault(r[0]//step*step, []).append(r)
    result = []
    for t, group in sorted(groups.items()):
        if t+step > asof or [r[0] for r in group] != list(range(t,t+step,HOUR)):
            continue
        result.append((t,group[0][1],max(r[2] for r in group),min(r[3] for r in group),
                       group[-1][4],sum(r[5] for r in group)))
    if not result or result[-1][0]+step != int(asof//step)*step or any(b[0]-a[0]!=step for a,b in zip(result,result[1:])):
        raise ValueError('missing complete timeframe')
    return result


def direction(rows, fast, slow):
    closes = [r[4] for r in rows]
    if len(closes)<slow:
        raise ValueError('warmup')
    a,b = scan.ema(closes,fast),scan.ema(closes,slow)
    return 'up' if closes[-1]>a>b else 'down' if closes[-1]<a<b else 'mixed'


def structure(rows):
    """Fixed, measurable descriptions; not probabilities of profitable moves."""
    if len(rows)<23:
        raise ValueError('warmup')
    prev,last=rows[-2:]
    window=rows[-22:-2]
    resistance=max(r[2] for r in window)
    support=min(r[3] for r in window)
    v=median(r[5] for r in window)
    ratio=last[5]/v if v>0 else None
    # Retest after a closed breakout, without assuming its intrabar sequence.
    retest=prev[4]>resistance and last[3]<=resistance and last[4]>resistance
    # A wick outside the previous range with close inside: observation, not proof of manipulation.
    sweep=last[3]<support and last[4]>support
    fake_up=last[2]>resistance and last[4]<=resistance
    return dict(resistance=resistance,support=support,volume_ratio=ratio,
                breakout=last[4]>max(r[2] for r in rows[-21:-1]),
                breakout_retest=retest,sweep_reclaim=sweep,fake_up=fake_up)


def features(hourly, asof):
    rows=[r for r in hourly if r[0]+HOUR<=asof]
    if len(rows)<14*24 or rows[-1][0]+HOUR!=int(asof//HOUR)*HOUR:
        raise ValueError('warmup or stale')
    daily=direction(aggregate(rows,DAY,asof),7,14)
    four=direction(aggregate(rows,4*HOUR,asof),10,20)
    one=structure(rows)
    trend=daily=='up' and four=='up'
    confirmed=one['volume_ratio'] is not None and one['volume_ratio']>=1.5
    return dict(daily=daily,four_hour=four,one_hour=one,trend=trend,
                breakout_retest=trend and one['breakout_retest'] and confirmed and not one['fake_up'],
                sweep_reclaim=trend and one['sweep_reclaim'] and confirmed and not one['fake_up'])


def download():
    pool,_=scan.build_universe(*[scan.fetch_result(scan.KRAKEN+k) for k in ('AssetPairs','Ticker')],minimum=C['minVolume'])
    # Limit the experiment before looking at outcomes; retain BTC as reference.
    pool=sorted(pool,key=lambda p:(p['symbol']!='BTC',-p['volume_eur_24h']))[:LIMIT]
    for p in pool:
        time.sleep(1.1)
        try:
            raw=scan.fetch_result(scan.KRAKEN+'OHLC?pair='+p['key']+'&interval=60')
            p['rows']=next(v for k,v in raw.items() if k!='last')
        except (ValueError,OSError,KeyError,StopIteration) as exc:
            p['collection_error']=type(exc).__name__+': '+str(exc)[:160]
    return pool


def compare(pool, asof):
    good=[]; hourly={}; rejected={}
    for p in pool:
        try:
            if 'collection_error' in p: raise ValueError(p['collection_error'])
            rows=candles(p['rows'],HOUR,asof)
            if len(rows)<15*24: raise ValueError('warmup')
            hourly[p['symbol']]=rows
            good.append(p)
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            rejected[p['symbol']]=str(exc)
    if 'BTC' not in hourly: raise ValueError('BTC history unavailable')
    frames=backtest.prepare(good,asof)
    variants={k:[] for k in ('reference',)+VARIANTS}
    n_candidates=0; n_valid=0
    for t,signals,bars in frames:
        at=t.timestamp()
        eligible=[]
        dynamic={k:[] for k in VARIANTS}
        if at < max(r[0][0]+15*DAY for r in hourly.values()): continue
        for s in signals:
            n_candidates+=1
            try: f=features(hourly[s['symbol']],at)
            except ValueError: continue
            n_valid+=1
            eligible.append(s)
            for k in VARIANTS:
                if f[k]: dynamic[k].append(s)
        variants['reference'].append((t,eligible,bars))
        for k in VARIANTS: variants[k].append((t,dynamic[k],bars))
    n=len(variants['reference'])
    if n<100: raise ValueError('less than 100 matched hours after warmup')
    a,b=n*3//5,n*4//5
    result={}
    for name,l,r in [('apprentissage',0,a),('validation',a,b),('test',b,n)]:
        result[name]={k:backtest.simulate(v[l:r],engine.REAL,C['validation']) for k,v in variants.items()}
        for k in VARIANTS:
            result[name][k]['delta_net_eur']=result[name][k]['net']-result[name]['reference']['net']
    return dict(pairs=list(hourly),rejected=rejected,matched_hours=n,
                candidate_coverage=[n_valid,n_candidates],threshold=C['validation'],
                windows={name:[str(variants['reference'][l][0]),str(variants['reference'][r-1][0])] for name,l,r in [('apprentissage',0,a),('validation',a,b),('test',b,n)]},
                comparisons=result,verdict='diagnostic uniquement; aucune activation ni choix de variante')


def snapshot(pool,asof):
    report={}
    for p in pool[:4]:
        sym=p['symbol']
        try:
            h=features(candles(p['rows'],HOUR,asof),asof)
            time.sleep(1.1)
            raw=scan.fetch_result(scan.KRAKEN+'OHLC?pair='+p['key']+'&interval=15')
            # Evaluate against the original snapshot time, not the current open candle.
            bars=candles(next(v for k,v in raw.items() if k!='last'),900,asof)
            report[sym]=dict(higher=h,fifteen_min=structure(bars),last_15m_end_utc=datetime.fromtimestamp(bars[-1][0]+900,UTC).isoformat())
        except (ValueError,TypeError,KeyError,IndexError,OSError,StopIteration) as exc:
            report[sym]={'error':type(exc).__name__+': '+str(exc)[:160]}
    return report


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--history',help='optional previously collected Kraken pool JSON; no synthetic market data')
    parser.add_argument('--asof',help='ISO instant of historical collection (required with --history)')
    parser.add_argument('--output',default='market-intelligence-output')
    args=parser.parse_args()
    if bool(args.history)!=bool(args.asof): parser.error('--history and --asof are required together')
    asof=stamp(args.asof).timestamp() if args.asof else time.time()
    if asof>time.time(): parser.error('future asof')
    report=dict(version=VERSION,execution_eligible=False,asof_utc=datetime.fromtimestamp(asof,UTC).isoformat(),
                limits=['current universe and spread (survivorship / look-ahead proxy), assumed depth, no historical book or news',
                        'short, previously inspected hourly history; no out-of-sample deployment decision',
                        '15m is a separate observation; not backtested from hourly data',
                        'read-only trader observation, not copy-trading; no live orders or portfolio changes'])
    if C['deadline'] and datetime.fromtimestamp(asof,UTC)>=stamp(C['deadline']):
        report['status']='deadline reached; no collection'
    else:
        try:
            pool=json.loads(Path(args.history).read_text()) if args.history else download()
            try: report['historical']=compare(pool,asof)
            except (ValueError,TypeError,KeyError,IndexError) as exc: report['historical_error']=str(exc)
            if not args.history: report['market_snapshot']=snapshot(pool,asof)
        except (ValueError,OSError,TypeError,KeyError,IndexError) as exc:
            report['market_error']=type(exc).__name__+': '+str(exc)[:160]
        if not args.history: report['public_traders']=observe()
    out=Path(args.output)
    out.mkdir(parents=True,exist_ok=True)
    (out/'report.json').write_text(dump(report))
    print(dump(report))


if __name__=='__main__':
    main()
