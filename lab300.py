"""Prospective public Bitstamp EUR research. Only GitHub issue 24 is writable."""
import concurrent.futures as cf
import datetime as dt
import json
import math
import os
import statistics
import sys
import time
import urllib.parse
import urllib.request
from cloud_context import api
from collector_presence import REPO
from common import stamp
from lab300_rules import ROLES,choose,corr,protective,regime,signals,vote,weights

ISSUE=24
PRIOR=(1798494840,)  # validated local witness, excluded from cloud averages
TARGET=300-len(PRIOR)
INIT='LAB300-v1 initialisation · simulation uniquement'
ASSETS='BTC ETH SOL XRP LTC ADA LINK AVAX DOT DOGE XLM BCH UNI AAVE NEAR ATOM'.split()
NAMES=['Référence BTC','Impulsion','Cassure confirmée','Tendance','Rebond','Régime BTC','Décorrélation','Comité uniforme','Comité adaptatif']
FEE=.004
SLIP=.0005
SPREAD=.003
def iso(t):
    return dt.datetime.fromtimestamp(t,dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')

def fetch(symbol,start,end):
    if symbol not in ASSETS or not 1<=((end-start)//60)<=1000:raise ValueError('range')
    params=urllib.parse.urlencode(dict(step=60,limit=(end-start)//60,start=start,end=end-1))
    url='https://www.bitstamp.net/api/v2/ohlc/'+symbol.lower()+'eur/?'+params
    with urllib.request.urlopen(url,timeout=8) as response:
        payload=json.loads(response.read(400000))['data']
    if payload['pair']!=symbol+'/EUR':raise ValueError('pair')
    series={}
    for b in payload['ohlc']:
        t=int(b['timestamp'])
        if t<start or t>=end:continue
        o,h,l,c,v=[float(b[k]) for k in ('open','high','low','close','volume')]
        if t%60 or t in series or not (0<l<=min(o,c)<=max(o,c)<=h<math.inf and 0<=v<math.inf):
            raise ValueError('invalid candle')
        series[t]=(o,h,l,c,v)
    return series

def batch(symbols,start,end):
    def one(s):
        try:return s,fetch(s,start,end)
        except (OSError,ValueError,TypeError,KeyError,OverflowError,IndexError):return s,{}
    with cf.ThreadPoolExecutor(4) as pool:return dict(pool.map(one,sorted(symbols)))

def prepare(data,cut,rows):
    fs={};returns={}
    history=[(dict(zip(ROLES,r[2])),r[3]) for r in rows]
    learned=weights(history)
    for symbol in sorted(data):
        series=data[symbol]
        bars=[series.get(t) for t in range(cut-1860,cut,60)]
        if None in bars:continue
        f=signals(bars)
        if not f:continue
        returns[symbol]={k:math.log(series[k][3]/series[k-60][3]) for k in range(cut-7200,cut,60)
                         if k in series and k-60 in series}
        fs[symbol]=f
    if 'BTC' not in fs or len(fs)<5:return None
    state=regime(fs['BTC']['m30'])
    for s,f in fs.items():
        v=dict(scanner=None if f['volume'] is None else (1 if f['volume']>=1.5 else -1),
               actualite=None,technique=1 if f['trend'] and f['m5']>0 else -1,
               trader=1 if f['m30']>100*(2*FEE+2*SLIP+SPREAD) else -1,
               risque=1 if f['volatility']<.5 and state!='baisse' else -1,
               sceptique=-1 if f['trap'] or f['spike'] else 1)
        f.update(asset=s,spread=SPREAD,regime=state,rho=corr(returns[s],returns['BTC']),
                 votes=v,adaptive=vote(v,learned),uniform=vote(v,weights([])))
    picked=choose(fs)
    witness=sorted(fs)[len(rows)%len(fs)]
    return dict(cut=cut,coverage=len(fs),witness=witness,votes=[fs[witness]['votes'][k] for k in ROLES],
                choices=[picked.get(k) for k in NAMES],
                vol={s:fs[s]['volatility'] for s in sorted({witness,*picked.values()})})

def score(series,start,vol):
    prices=[series.get(t) for t in range(start,start+1800,60)]
    if None in prices:return None
    entry=prices[0][0]*(1+SPREAD)/(1+SPREAD/2)*(1+FEE)*(1+SLIP)
    path=[100*(b[3]/(1+SPREAD/2)*(1-FEE)*(1-SLIP)/entry-1) for b in prices]
    return [round(100*path[-1]),round(100*protective(path,vol)[0])]

def finish(p,data):
    results={s:score(data.get(s,{}),p['start'],v) for s,v in p['vol'].items()}
    if not results.get('BTC') or not results.get(p['witness']):return None
    return [p['start'],ASSETS.index(p['witness']),p['votes'],results[p['witness']][0],
            [None if s is None else [ASSETS.index(s),*(results[s] or [None,None])] for s in p['choices']]]

def validate(d):
    if d['schema']!='lab300.v1' or d['execution_eligible'] is not False or len(d['rows'])>TARGET:
        raise ValueError('schema')
    end=PRIOR[-1]+1800
    for t,w,v,n,choices in d['rows']:
        if not (t>=end and t%60==0 and 0<=w<len(ASSETS) and len(v)==6 and len(choices)==9
                and all(x in (None,1,-1) for x in v) and type(n) is int and choices[0][0]==0
                and type(choices[0][1]) is int):raise ValueError('invalid observation')
        end=t+1800
    p=d['pending']
    if p and not (end<=p['start'] and p['cut']<p['start'] and p['start']%60==0 and set(p['vol'])<=set(ASSETS)
                  and p['witness'] in p['vol'] and len(p['choices'])==9 and p['choices'][0]=='BTC'
                  and all(s is None or s in p['vol'] for s in p['choices'])):raise ValueError('pending')
    return d

def parse(issue):
    if issue['state']!='open':raise ValueError('closed')
    body=issue['body']
    if body==INIT:return dict(schema='lab300.v1',execution_eligible=False,rows=[],pending=None,missed=0)
    return validate(json.loads(body.split('```json\n',1)[1].split('\n```',1)[0]))

def render(d):
    validate(d)
    lines=['## Laboratoire EUR · '+str(len(d['rows'])+len(PRIOR))+' / 300 fenêtres validées',
           'Une fenêtre locale validée le 28/12/2026 à 21 h 54 UTC, puis uniquement des fenêtres GitHub. Moyennes cloud séparées.',
           'Simulation Bitstamp · sélections enregistrées avant entrée · 30 minutes sans chevauchement · aucune transaction.',
           'Frais 0,40 % et glissement 0,05 % par côté. Spread supposé 0,30 %. Bougies minute, sans carnet. Les moyennes portent sur les seules sélections mesurables.',
           'Fenêtres non retenues : '+str(d['missed'])]
    p=d['pending']
    if p:
        lines+=['Prochaine mesure : '+iso(p['start'])+' → '+iso(p['start']+1800)+' · témoin '+p['witness']+' · '+str(p['coverage'])+' actifs examinés.']
    lines+=['','| Stratégie | Sélection figée | Mesures | Net moyen | Protection |','|---|---|---:|---:|---:|']
    for i,name in enumerate(NAMES):
        a=[r[4][i] for r in d['rows'] if r[4][i] and r[4][i][1] is not None]
        means=[f'{statistics.mean(x[k] for x in a)/100:+.3f} %' if a else '—' for k in (1,2)]
        lines.append('| '+' | '.join([name,(p['choices'][i] or 'abstention') if p else '—',str(len(a)),*means])+' |')
    lines+=['','<details><summary>Registre compact · points de base</summary>','','```json',json.dumps(d,separators=(',',':'),allow_nan=False),'```','','</details>']
    body='\n'.join(lines)
    if len(body)>65000:raise ValueError('issue capacity')
    return body

def advance(d,updated,clock=time.time,read=batch):
    now=clock()
    if len(d['rows'])>=TARGET:return False
    p=d['pending']
    if p:
        start=p['start']
        if now<start+1860:return False
        row=None
        if updated<start:
            row=finish(p,read(p['vol'],start,start+1800))
            if row is None and now-start<86400:return False
        if row:d['rows'].append(row)
        else:d['missed']+=1
        d['pending']=None
    if len(d['rows'])<TARGET:
        cut=int(clock()//60)*60-60
        proposal=prepare(read(ASSETS,cut-7260,cut),cut,d['rows'])
        if proposal and clock()-cut<240:
            proposal['start']=int(clock()//60)*60+2*60
            d['pending']=proposal
    return bool(p or d['pending'])

def main():
    if sys.argv[1:]==['--publish']:
        if (os.getenv('GITHUB_REPOSITORY')!=REPO or os.getenv('GITHUB_REF')!='refs/heads/main'
            or os.getenv('GITHUB_ACTIONS')!='true'):raise RuntimeError('restricted')
        issue=api(ISSUE)
        if issue['state']!='open':return
        d=parse(issue)
        if advance(d,stamp(issue['updated_at']).timestamp()):
            body=render(d)
            if api(ISSUE)['body']!=issue['body']:raise RuntimeError('concurrent writer')
            if api(ISSUE,body)['body']!=body:raise RuntimeError('publication failed')
        print('valid',len(d['rows']),'pending',bool(d['pending']))
        if not d['pending'] and len(d['rows'])<TARGET:raise RuntimeError('no eligible data')
    else:
        cut=int(time.time()//60)*60-60
        print(prepare(batch(ASSETS,cut-7260,cut),cut,[]))
if __name__=='__main__':main()
