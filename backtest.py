"""Chronological OHLC simulation. Never accesses the live portfolio."""
import argparse
import time
from datetime import datetime
import scan
import engine as e
from common import C,UTC,dump,publish,read
from metrics import stats,summary


def download():
    pool,_ = scan.build_universe(*[scan.fetch_result(scan.KRAKEN+k) for k in ('AssetPairs','Ticker')],minimum=C['minVolume'])
    for p in sorted(pool,key=lambda p:-p['volume_eur_24h'])[:C['pairs']]:
        time.sleep(C['pause'])
        try:
            raw = scan.fetch_result(scan.KRAKEN+'OHLC?pair='+p['key']+'&interval=60')
            p['rows'] = next(v for k,v in raw.items() if k!='last')
        except Exception as exc:
            print(p['symbol'],type(exc).__name__)
    return pool


def prepare(pool,now):
    markets = {}
    for p in sorted(pool,key=lambda p:-p['volume_eur_24h'])[:C['pairs']]:
        try:
            rows = [r for r in p['rows'] if r[0]+3600<=now]
            for i in range(scan.MIN_CANDLES,len(rows)+1):
                scan.parse_candles(rows[max(0,i-120):i],now)
            if len(rows)>scan.MIN_CANDLES+3:
                markets[p['symbol']] = (p,{r[0]:r for r in rows})
        except (ValueError,TypeError,KeyError,IndexError):
            print('exclu',p['symbol'])
    times = sorted(set.intersection(*(set(r) for _,r in markets.values())))
    if 'BTC' not in markets or len(times)<=scan.MIN_CANDLES+3:
        raise ValueError('historique insuffisant')
    frames = []
    for i in range(scan.MIN_CANDLES,len(times)):
        t = times[i]
        signals,bars = [],{}
        for sym in sorted(markets,key=lambda s:s!='BTC'):
            p,rows = markets[sym]
            candles = scan.parse_candles([rows[k] for k in times[max(0,i-120):i]],t)
            a = scan.analyse(sym,candles,p['spread'],None if sym=='BTC' else btc)
            if sym=='BTC':
                btc = a['change_24h_pct']/100
                bear = btc*100 < C['bear'] and a['close']<a['ema50']
            if not a['excluded_pump']:
                signals.append(dict(p,score=a['score_code'],atr14=a['atr14'],bear=bear,platform='kraken_public'))
            o,h,l,c = map(float,rows[t][1:5])
            half = p['spread']/(2+p['spread'])
            bars[sym] = (o,h,l,c,half)
        frames.append((datetime.fromtimestamp(t,UTC),sorted(signals,key=lambda a:-a['score']),bars))
    return frames


def simulate(frames,mode,threshold=0):
    s = {e.CASH:C['capital'],e.OPEN:[],e.CLOSED:[],'transactions':[],'frais_cumules_eur':0}
    curve = [C['capital']]
    for t,signals,bars in frames:
        s['decision_id'] = str(t)
        def quotes(p):
            o,_,_,_,half = bars[p['symbol']]
            return [(o*(1-half),C['capital']*C['depth']*2/o)],[(o*(1+half),C['capital']*C['depth']*2/o)]
        e.mark(s,t)
        for p in list(s[e.OPEN]):
            e.manage(s,p,t,quotes(p),mode)
        for a in signals:
            if a['score']<threshold or e.enter(s,a,t,quotes,mode)=='entree':
                break
        for p in list(s[e.OPEN]):
            _,h,l,c,half = bars[p['symbol']]
            e.manage(s,p,t,quotes(p),mode,tuple(v*(1-half) for v in (l,h,c)))
        curve.append(s[e.NAV])
    result = stats(s[e.CLOSED],curve,mode)
    result.update(BTC_net=C['capital']*(frames[-1][2]['BTC'][3]/frames[0][2]['BTC'][0]-1),
                  open=len(s[e.OPEN]),fees=s['frais_cumules_eur'])
    return result


def verdict(m):
    if m['trades']<30:
        return 'non concluant'
    return 'viable' if m['R']>0 and m['net']>0 else 'non viable'


def run(pool,now):
    frames = prepare(pool,now)
    cut = len(frames)*2//3
    report = dict(paires=list(frames[0][2]),debut=str(frames[0][0]),test=str(frames[cut][0]),
                  derniere_ouverture=str(frames[-1][0]),heures=len(frames),config=C)
    md = '# Backtest EUR\n\nBiais de survie (paires actuelles), un seul régime (~30 jours), exécution idéalisée. Spread actuel constant, profondeur supposée suffisante, contexte nul. Sélection et spread contemporains indisponibles. Positions finales au bid. Aucun ajustement.\n\n'
    for mode in C['fees']:
        part = report[mode] = {}
        md += '## '+mode+'\n\n'
        for name,subset in [('total',frames),('apprentissage',frames[:cut]),('test',frames[cut:])]:
            m = part[name] = simulate(subset,mode)
            md += '**'+name+'** '+summary(m)+' · BTC net '+str(round(m['BTC_net'],2))+' €\n\n'
        md += '|Score minimal test|Trades|R|Net €|\n|---|---:|---:|---:|\n'
        part['seuils'] = {}
        for n in range(4,8):
            m = part['seuils'][str(n)] = simulate(frames[cut:],mode,n)
            md += f"|≥ {n}|{m['trades']}|{m['R']}|{m['net']:.2f}|\n"
        md += '\n'
    report['verdict'] = verdict(report[e.REAL]['test'])
    publish({'data/backtest.json':dump(report),'docs/BACKTEST.md':md+'Verdict sur test réaliste **'+report['verdict']+'**\n'})
    print(report['verdict'],report['paires'],report[e.REAL]['test'])


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--history')
    args = parser.parse_args()
    run(read(args.history) if args.history else download(),time.time())
