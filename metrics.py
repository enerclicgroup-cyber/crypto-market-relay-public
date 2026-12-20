import math
import statistics
from pathlib import Path
from common import C,dump,stamp


def stats(closed,curve,mode):
    nets = [p['results'][mode] for p in closed]
    r = [v/p['risk'] for v,p in zip(nets,closed)]
    n = len(r)
    wins = [v for v in nets if v>0]
    losses = [v for v in nets if v<0]
    peak = C['capital']
    dd = 0
    for v in curve:
        peak = max(peak,v)
        dd = max(dd,1-v/peak)
    mean = statistics.mean(r) if n else None
    ci = 1.96*statistics.stdev(r)/math.sqrt(n) if n>=10 else None
    return dict(trades=n,win_pct=100*len(wins)/n if n else None,
                gain=statistics.mean(wins) if wins else None,loss=statistics.mean(losses) if losses else None,
                R=mean,IC95=[mean-ci,mean+ci] if ci is not None else None,
                profit_factor=sum(wins)/-sum(losses) if losses else None,drawdown_pct=100*dd,
                net=curve[-1]-C['capital'],net_pct=100*(curve[-1]/C['capital']-1),
                prudence='échantillon insuffisant, aucune conclusion' if n<30 else '')


def summary(m):
    def fmt(x):
        return 'n.d.' if x is None else str(round(x,4))
    return ' · '.join(k+' '+fmt(m[k]) for k in ('trades','win_pct','gain','loss','R','profit_factor','drawdown_pct','net','net_pct'))+' · IC95 '+str(m['IC95'] or 'n.d.')+' '+m['prudence']


def previous(path):
    return Path(path).read_text() if Path(path).exists() else ''


def reports(s,event,btc):
    path = 'data/equity.csv'
    csv = previous(path) or 'date,capital,cash,positions,BTC,benchmark,optimiste,investi\n'
    rows = [line.split(',') for line in csv.splitlines()[1:]]
    base = next((float(r[4]) for r in rows if r[4]),btc)
    ref = C['capital']*btc/base if btc and base else None
    nav,cash = s['capital_actuel_eur'],s['cash_eur']
    opt = nav+sum(x['costs']['realiste']-x['costs']['optimiste'] for x in s['transactions'])
    row = [event['date'],nav,cash,nav-cash,btc or '',ref or '',opt,int(bool(s['positions_ouvertes']))]
    csv += ','.join(map(str,row))+'\n'
    rows.append(row)
    seconds = sum((stamp(b[0])-stamp(a[0])).total_seconds()*int(a[7]) for a,b in zip(rows,rows[1:]))
    m = dict(date=s['date'],event=s['evenement'],capital=nav,cash=cash,open=len(s['positions_ouvertes']),
             heures_investies=seconds/3600,frais=s['frais_cumules_eur'],abstentions=s['compteur_abstentions'],
             BTC=ref,ecart=nav-ref if ref else None)
    if s.get('final'):
        m.update(derniere_valorisation=event['valorisation'],echeance=C['deadline'],
                 positions=s['positions_ouvertes'],clotures=s['positions_fermees'],
                 pnl_realise=s['pnl_realise_eur'],pnl_latent=s['pnl_latent_eur'])
    md = '# Simulation EUR\n\n'+dump({k:v for k,v in m.items() if k not in ('positions','clotures')})+'\n'
    for mode,i in [('realiste',1),('optimiste',6)]:
        m[mode] = stats(s['positions_fermees'],[float(r[i]) for r in rows],mode)
        md += '## '+mode+'\n\n'+summary(m[mode])+'\n\n'
    return {path:csv,'data/metrics.json':dump(m),'docs/RESULTS.md':md}
