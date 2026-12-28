"""Fixed chronological experiments. No live trading or account writes."""
import time
import backtest
import engine
import scan
import trade_quality as quality
from candle_experiment import ASSETS
from common import C, dump
from metrics import MIN_TRADES

VARIANTS=('reference','no_false_breakout','aligned_regime','net_ratio_1_5','combined','net_breakeven')


def choose(a,btc,name):
    q=quality.diagnose(a,btc)
    no_trap=q['patterns_known'] and not q['objections']
    trend=q['market_regime']=='up' and q['asset_regime']=='up'
    ratio=q['economics'] is not None and q['economics']['net_ratio']>=1.5
    return {'reference':True,'no_false_breakout':no_trap,'aligned_regime':trend,
            'net_ratio_1_5':ratio,'combined':no_trap and trend and ratio,'net_breakeven':True}[name]


def compare(frames):
    n=len(frames)
    if n<100: raise ValueError('insufficient matched hours')
    scenarios={name:[] for name in VARIANTS}
    for t,signals,bars in frames:
        btc=next((a for a in signals if a['symbol']=='BTC'),None)
        for name in VARIANTS:
            scenarios[name].append((t,[a for a in signals if choose(a,btc,name)],bars))
    a,b=n*3//5,n*4//5
    def measure(name,l,r):
        return backtest.simulate(scenarios[name][l:r],engine.REAL,C['validation'],
                                 net_breakeven=name=='net_breakeven')
    result={'variants':list(VARIANTS),'hours':n,'execution_eligible':False,'mode':'research_only',
            'windows':{},'first':frames[0][0].isoformat(),'last':frames[-1][0].isoformat()}
    for label,l,r in [('train',0,a),('validation',a,b),('test',b,n)]:
        result['windows'][label]={name:measure(name,l,r) for name in VARIANTS}
    def credible(m,base):
        t=m['risk_adjusted']['t_stat_hac']
        return (m['trades']>=MIN_TRADES and m['net']>max(0,base['net']) and
                m['R'] is not None and m['R']>0 and m['profit_factor'] is not None and
                m['profit_factor']>1 and m['drawdown_pct']<=base['drawdown_pct'] and t is not None and t>2)
    tr,va,te=(result['windows'][k] for k in ('train','validation','test'))
    candidates=[name for name in VARIANTS[1:] if credible(tr[name],tr['reference']) and credible(va[name],va['reference'])]
    selected=max(candidates,key=lambda k:va[k]['net']) if candidates else None
    result.update(selected_on_train_validation=selected,
                  test_screen_passed=bool(selected and credible(te[selected],te['reference'])),
                  deployment='NO: independent future sample required',
                  limitations='Current universe/spread/volume proxies; hourly idealized fills; reused history; multiple comparisons; no historic depth or actual trader flows.')
    return result


def main():
    asof=time.time()
    pool,_=scan.build_universe(*[scan.fetch_result(scan.KRAKEN+k) for k in ('AssetPairs','Ticker')],minimum=C['minVolume'])
    available=[]
    for p in pool:
        if p['symbol'] not in ASSETS: continue
        try:
            time.sleep(.5)
            raw=scan.fetch_result(scan.KRAKEN+'OHLC?pair='+p['key']+'&interval=60')
            p['rows']=next(v for k,v in raw.items() if k!='last')
            available.append(p)
        except (OSError,ValueError,KeyError,StopIteration) as exc:
            print('Source indisponible',p['symbol'],type(exc).__name__)
    r=compare(backtest.prepare(available,asof));r['pairs']=[p['symbol'] for p in available]
    print(dump(r))
    print('|Fenêtre|Variante|Trades|Net EUR|Drawdown %|')
    print('|---|---|---:|---:|---:|')
    for window,variants in r['windows'].items():
        for name,m in variants.items():
            print(f"|{window}|{name}|{m['trades']}|{m['net']:.2f}|{m['drawdown_pct']:.2f}|")
    print('Selected for future research:',r['selected_on_train_validation'],'No deployment')

if __name__=='__main__': main()
