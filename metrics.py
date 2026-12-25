import math
import statistics
from pathlib import Path
from common import C,dump,stamp


# Risque sans rémunération du cash, rendements horaires nets uniquement.
# Pas d'extrapolation annuelle ni de prix inventé entre observations.
MIN_RETURNS = 30
MIN_TRADES = 30
EULER_GAMMA = 0.5772156649015329


def hourly_returns(points,sample_minute=0):
    """Last observation at/before each UTC hour, at most 15 min old.
    Never bridge a missing hour, never use a future observation."""
    rows = sorted({t.timestamp(): float(v) for t,v in points}.items())
    if not rows or any(not math.isfinite(v) or v <= 0 for _,v in rows):
        return []
    offset = sample_minute*60
    first = math.ceil((rows[0][0]-offset)/3600)*3600+offset
    last = math.floor((rows[-1][0]-offset)/3600)*3600+offset
    result, i, prev = [], -1, None
    for boundary in range(first,last+1,3600):
        while i+1<len(rows) and rows[i+1][0]<=boundary:
            i += 1
        if i<0 or boundary-rows[i][0]>900:
            prev = None
            continue
        if prev is not None and prev[0]==boundary-3600 and prev[1]!=rows[i][0]:
            result.append((boundary,rows[i][1]/prev[2]-1))
        prev = (boundary,rows[i][0],rows[i][1])
    return result


def risk_adjusted(points,sample_minute=0):
    returns = hourly_returns(points,sample_minute)
    n = len(returns)
    result = dict(period='heure UTC',risk_free_per_period=0,returns=n,sample_minute_utc=sample_minute,
                  sharpe=None,t_stat=None,t_stat_hac=None,skewness=None,kurtosis=None,
                  hac_lags=None,prudence='échantillon horaire insuffisant ou variance nulle')
    if n < MIN_RETURNS:
        return result
    values = [v for _,v in returns]
    mean = statistics.mean(values)
    std = statistics.stdev(values)
    if not math.isfinite(std) or std<=1e-15:
        return result
    sr = mean/std
    centered = [v-mean for v in values]
    m2 = statistics.mean(v*v for v in centered)
    skew = statistics.mean((v/math.sqrt(m2))**3 for v in centered)
    kurt = statistics.mean((v/math.sqrt(m2))**4 for v in centered)
    # Newey-West variance; look up actual hourly lags, not compressed gaps.
    lag = min(n-1,max(1,int(4*(n/100)**(2/9))))
    bytime = {t:v-mean for t,v in returns}
    longrun = m2
    for k in range(1,lag+1):
        cov = sum(v*bytime.get(t-k*3600,0.0) for t,v in bytime.items())/n
        longrun += 2*(1-k/(lag+1))*cov
    result.update(sharpe=sr,t_stat=sr*math.sqrt(n),
                  t_stat_hac=mean*math.sqrt(n/longrun) if longrun>1e-30 else None,
                  skewness=skew,kurtosis=kurt,hac_lags=lag,
                  prudence='Sharpe horaire non annualisé; HAC approximatif; dépendance et faible nombre de trades limitent la conclusion')
    return result


def deflated_sharpe(trials):
    """Exploratory Bailey–López de Prado DSR, only for declared comparable trials.
    Record all variants including failures; no claim that these are all past trials."""
    valid = [m for m in trials if m.get('sharpe') is not None]
    count = len(trials)
    result = dict(trials=count,valid_trials=len(valid),benchmark_sharpe=None,
                  probabilities=[None]*count,
                  prudence='exploratoire; historique des essais incomplet, dépendance non corrigée')
    if count<2 or len(valid)!=count or len({m['returns'] for m in valid})!=1:
        return result
    normal = statistics.NormalDist()
    spread = statistics.stdev(m['sharpe'] for m in valid)
    if spread<=1e-15:
        return result
    sr0 = spread*((1-EULER_GAMMA)*normal.inv_cdf(1-1/count)
                  +EULER_GAMMA*normal.inv_cdf(1-1/(count*math.e)))
    result['benchmark_sharpe'] = sr0
    for i,m in enumerate(trials):
        sr = m['sharpe']
        variance = 1-m['skewness']*sr + (m['kurtosis']-1)*sr**2/4
        if variance>0 and m['returns']>=MIN_RETURNS:
            result['probabilities'][i] = normal.cdf((sr-sr0)*math.sqrt((m['returns']-1)/variance))
    return result


def stats(closed,curve,mode,points=None,sample_minute=0):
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
                prudence='échantillon insuffisant, aucune conclusion' if n<MIN_TRADES else '',
                risk_adjusted=risk_adjusted(points or [],sample_minute))


def summary(m):
    def fmt(x):
        return 'n.d.' if x is None else str(round(x,4))
    return ' · '.join(k+' '+fmt(m[k]) for k in ('trades','win_pct','gain','loss','R','profit_factor','drawdown_pct','net','net_pct'))+' · IC95 '+str(m['IC95'] or 'n.d.')+' '+m['prudence']+' · Sharpe/h '+fmt(m['risk_adjusted']['sharpe'])+' · t-HAC '+fmt(m['risk_adjusted']['t_stat_hac'])+' · observations '+str(m['risk_adjusted']['returns'])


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
        m[mode] = stats(s['positions_fermees'],[float(r[i]) for r in rows],mode,
                        [(stamp(r[0]),float(r[i])) for r in rows],(C['minute']+15)%60)
        md += '## '+mode+'\n\n'+summary(m[mode])+'\n\n'
    return {path:csv,'data/metrics.json':dump(m),'docs/RESULTS.md':md}
