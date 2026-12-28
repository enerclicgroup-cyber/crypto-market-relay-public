"""Chronological OHLC simulation. Never accesses the live portfolio."""
import argparse
import time
from datetime import datetime, timedelta
import scan
import committee
from collections import Counter
import engine as e
from common import C,UTC,dump,publish,read
from metrics import stats,summary,deflated_sharpe,MIN_TRADES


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
                signals.append(dict({k:v for k,v in p.items() if k != 'rows'}, **a,
                                    score=a['score_code'],bear=bear,platform='kraken_public'))
            o,h,l,c = map(float,rows[t][1:5])
            half = p['spread']/(2+p['spread'])
            bars[sym] = (o,h,l,c,half)
        frames.append((datetime.fromtimestamp(t,UTC),sorted(signals,key=lambda a:-a['score']),bars))
    return frames


def simulate(frames,mode,threshold=0,committee_filter=False,net_breakeven=False):
    s = {e.CASH:C['capital'],e.OPEN:[],e.CLOSED:[],'transactions':[],'frais_cumules_eur':0}
    curve = [C['capital']]
    objections = Counter()
    for t,signals,bars in frames:
        s['decision_id'] = str(t)
        def quotes(p):
            o,_,_,_,half = bars[p['symbol']]
            return [(o*(1-half),C['capital']*C['depth']*2/o)],[(o*(1+half),C['capital']*C['depth']*2/o)]
        e.mark(s,t)
        for p in list(s[e.OPEN]):
            e.manage(s,p,t,quotes(p),mode)
        for a in signals:
            if a['score']<threshold:
                break
            if committee_filter:
                opinion = committee.sceptic(a)
                if opinion['avis'] != 'aucune_objection_technique':
                    objections.update(opinion['motifs'])
                    continue
            if e.enter(s,a,t,quotes,mode)=='entree':
                break
        for p in list(s[e.OPEN]):
            _,h,l,c,half = bars[p['symbol']]
            e.manage(s,p,t,quotes(p),mode,tuple(v*(1-half) for v in (l,h,c)))
            if net_breakeven and p in s[e.OPEN] and p['stop']>=p['entry']:
                slip=C['slip'] if mode==e.REAL else 0
                candidate=-p['flow']/(p['q']*(1-slip)*(1-C['fees'][mode]))
                # The higher stop is effective only from the next hour.
                if p['stop']<candidate<c*(1-half):
                    p['stop']=candidate
        curve.append(s[e.NAV])
    result = stats(s[e.CLOSED],curve,mode,[(frames[0][0],curve[0])]+[(f[0]+timedelta(hours=1),v) for f,v in zip(frames,curve[1:])])
    result.update(BTC_net=C['capital']*(frames[-1][2]['BTC'][3]/frames[0][2]['BTC'][0]-1),
                  open=len(s[e.OPEN]),fees=s['frais_cumules_eur'])
    if committee_filter:
        result['objections_candidatures'] = dict(objections)
    return result


THRESHOLDS = (4,5,6,7)


def positive(m):
    return m['trades']>=MIN_TRADES and m['R'] is not None and m['R']>0 and m['net']>0


def verdict(m,selected=False):
    if m['trades']<MIN_TRADES:
        return 'non concluant'
    if m['R']<=0 or m['net']<=0:
        return 'non viable sur cette fenêtre'
    robust = m.get('risk_adjusted',{}).get('t_stat_hac')
    if not selected or robust is None or robust<=2:
        return 'non concluant'
    # Even a strong historical result is not proof or a live deployment signal.
    return 'prometteur à confirmer prospectivement'


def select_threshold(train,validation,dsr):
    eligible = []
    for i,n in enumerate(THRESHOLDS):
        a,b = train[str(n)],validation[str(n)]
        prob = dsr['probabilities'][i]
        t = b['risk_adjusted']['t_stat_hac']
        if positive(a) and positive(b) and prob is not None and prob>=.95 and t is not None and t>2:
            eligible.append((b['R'],n))
    return max(eligible)[1] if eligible else None


def run(pool,now):
    frames = prepare(pool,now)
    # Thresholds selected only on chronological training and validation.
    # This historical window has already been inspected; do not call it pristine.
    cut1,cut2 = len(frames)*3//5,len(frames)*4//5
    if not 0<cut1<cut2<len(frames):
        raise ValueError('fenêtres insuffisantes')
    train,validation,test = frames[:cut1],frames[cut1:cut2],frames[cut2:]
    report = dict(paires=list(frames[0][2]),debut=str(frames[0][0]),
                  validation=str(validation[0][0]),test=str(test[0][0]),
                  derniere_ouverture=str(frames[-1][0]),heures=len(frames),config=C,
                  methodology='60/20/20 chronologique; seuils 4/5/6/7 fixés avant ce calcul; historique déjà consulté, nouveau test prospectif nécessaire')
    md = '# Backtest EUR\n\nBiais de survie (paires actuelles), un seul régime (~30 jours), exécution idéalisée. Spread actuel constant, profondeur supposée suffisante, contexte nul. Positions finales au bid. Les données historiques ont déjà été consultées. Comparaison des seuils uniquement sur apprentissage et validation; test final non utilisé pour choisir. Aucune modification du bot.\n\n'
    for mode in C['fees']:
        part = report[mode] = {}
        part['seuils_apprentissage'] = {str(n):simulate(train,mode,n) for n in THRESHOLDS}
        part['seuils'] = {str(n):simulate(validation,mode,n) for n in THRESHOLDS}
        part['deflated_sharpe'] = deflated_sharpe([part['seuils'][str(n)]['risk_adjusted'] for n in THRESHOLDS])
    real = report[e.REAL]
    selected = select_threshold(real['seuils_apprentissage'],real['seuils'],real['deflated_sharpe'])
    report['seuil_selectionne'] = selected
    report['seuil_test'] = selected if selected is not None else C['validation']
    report['test_diagnostic'] = selected is None
    for mode in C['fees']:
        part = report[mode]
        md += '## '+mode+'\n\n'
        md += '|Seuil validation|Trades|R|Net €|Sharpe/h|t-HAC|DSR|\n|---|---:|---:|---:|---:|---:|---:|\n'
        for i,n in enumerate(THRESHOLDS):
            m = part['seuils'][str(n)]
            q = m['risk_adjusted']
            md += f"|≥ {n}|{m['trades']}|{m['R']}|{m['net']:.2f}|{q['sharpe']}|{q['t_stat_hac']}|{part['deflated_sharpe']['probabilities'][i]}|\n"
        md += '\nDSR exploratoire limité aux essais déclarés, sans correction de dépendance; ne prédit pas la rentabilité.\n\n'
        n = report['seuil_test']
        for name,subset in [('total',frames),('apprentissage',train),('validation',validation),('test',test)]:
            m = part[name] = simulate(subset,mode,n)
            md += '**'+name+'** '+summary(m)+' · BTC net '+str(round(m['BTC_net'],2))+' €\n\n'
    # One fixed, predeclared comparison, not another threshold optimisation.
    # Same realistic costs, same reference minimum, same chronological slices.
    # Do NOT use these results to select a live policy.
    comparison = report['comparaison_comite'] = dict(
        version=committee.POLICY, seuil=C['validation'], mode=e.REAL,
        statut='diagnostic sans selection ni deploiement',
        limites='filtre sceptique technique seulement; ni actualites historiques ni carnets reels')
    md += '## Comparaison fixe du comité (réaliste)\n\n'
    md += 'Règles identiques sauf objections techniques, seuil de référence fixé à '+str(C['validation'])+'. Aucune sélection ou activation sur ce test. Actualités non simulées.\n\n'
    md += '|Fenêtre|Stratégie|Trades|R|Net €|Drawdown %|Sharpe/h|t-HAC|\n|---|---|---:|---:|---:|---:|---:|---:|\n'
    for name,subset in [('apprentissage',train),('validation',validation),('test',test)]:
        baseline = simulate(subset,e.REAL,C['validation'])
        filtered = simulate(subset,e.REAL,C['validation'],committee_filter=True)
        comparison[name] = dict(reference=baseline,comite=filtered,
                                delta_net_eur=filtered['net']-baseline['net'])
        for label,m in [('Référence',baseline),('Comité',filtered)]:
            q = m['risk_adjusted']
            md += f"|{name}|{label}|{m['trades']}|{m['R']}|{m['net']:.2f}|{m['drawdown_pct']}|{q['sharpe']}|{q['t_stat_hac']}|\n"
    md += '\nCe diagnostic est distinct du DSR exploratoire des quatre seuils, qui ne tient pas compte de cette hypothèse supplémentaire. Une nouvelle période prospective est requise.\n\n'
    report['verdict'] = verdict(real['test'],selected is not None)
    md += 'Seuil sélectionné sur le scénario réaliste : '+str(selected)+'; diagnostic de référence si aucun seuil n’est qualifié.\n\n'
    publish({'data/backtest.json':dump(report),'docs/BACKTEST.md':md+'Verdict sur test réaliste **'+report['verdict']+'**\n'})
    print(report['verdict'],report['paires'],real['test'])


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--history')
    args = parser.parse_args()
    run(read(args.history) if args.history else download(),time.time())
