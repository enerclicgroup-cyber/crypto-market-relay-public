import statistics as st,math,collections
ROLES=('scanner','actualite','technique','trader','risque','sceptique')
def corr(a,b):
    keys=a.keys()&b.keys()
    if len(keys)<30:return None
    x=[a[t] for t in keys];y=[b[t] for t in keys]
    if min(sum(v!=0 for v in x),sum(v!=0 for v in y))<10:return None
    if min(st.pstdev(x),st.pstdev(y))==0:return None
    return round(st.correlation(x,y),4)
def signals(bars):
    # Liste continue de 31 bougies closes de la même place.
    c=[b[3] for b in bars]
    if len(c)!=31 or min(c)<=0:return None
    r=[100*(y/x-1) for x,y in zip(c,c[1:])]
    top=max(b[1] for b in bars[-21:-1])
    o,h,l,last,v=bars[-1]
    vol=st.mean(b[4] for b in bars[-21:-1])
    ratio=v/vol if vol>0 else None
    false=h>top and last<=top and v>0
    spike=bool(ratio and ratio>=4 and abs(r[-1])>=max(.5,3*st.pstdev(r[:-1])))
    return dict(m30=100*(last/c[0]-1),m5=100*(last/c[-6]-1),volatility=st.pstdev(r),volume=ratio,
                trap=false,spike=spike,breakout=last>top and v>0,trend=last>st.mean(c[-5:])>st.mean(c[-20:]))
def regime(m):
    return 'hausse' if m>.25 else 'baisse' if m<-.25 else 'latéral'
def weights(history):
    out={}
    for role in ROLES:
        votes=[(v[role],net) for v,net in history if v.get(role) in (-1,1) and net!=0]
        groups=[[int(v*n>0) for v,n in votes if v==s] for s in (-1,1)]
        eligible=len(votes)>=30 and min(map(len,groups))>=10
        rate=st.mean((sum(g)+5)/(len(g)+10) for g in groups)
        out[role]=dict(n=len(votes),positive=len(groups[1]),negative=len(groups[0]),weight=round(max(.75,min(1.25,2*rate)),3) if eligible else 1,eligible=eligible)
    return out
def vote(v,w):
    present=[k for k in ROLES if v.get(k) in (-1,1)]
    if len(present)<3:return None
    return sum(v[k]*w[k]['weight'] for k in present)/sum(w[k]['weight'] for k in present)
def protective(path,vol):
    # Rendements nets en points de pourcentage. Sortie au relevé constaté.
    peak=0;distance=max(.6,min(2,vol*5))
    for i,x in enumerate(path,1):
        peak=max(peak,x)
        if x<=-1.5 or (peak>=distance and x<=max(0,peak-distance)):return x,i
    return path[-1],len(path)
def choose(data):
    selected={}
    def pick(label,cond,key):
        choices=[k for k,v in data.items() if cond(v)]
        if choices:selected[label]=max(sorted(choices),key=lambda k:key(data[k]))
    pick('Référence BTC',lambda v:v['asset']=='BTC',lambda v:-v['spread'])
    pick('Impulsion',lambda v:v['m30']>0,lambda v:v['m30'])
    def clean(v):return not (v['trap'] or v['spike'])
    pick('Cassure confirmée',lambda v:clean(v) and v['breakout'] and (v['volume'] or 0)>1.5,lambda v:v['m5'])
    pick('Tendance',lambda v:clean(v) and v['trend'] and v['m30']>0,lambda v:v['m30'])
    pick('Rebond',lambda v:clean(v) and v['m30']<0<v['m5'],lambda v:-v['m30'])
    def adaptive(v):
        if not clean(v) or v['regime']=='baisse':return False
        return v['trend'] and v['m30']>0 if v['regime']=='hausse' else v['m30']<0<v['m5']
    pick('Régime BTC',adaptive,lambda v:v['m5'])
    pick('Décorrélation',lambda v:clean(v) and v['m30']>0 and v['rho'] is not None and abs(v['rho'])<.5,lambda v:v['m30'])
    for name,key in [('Comité uniforme','uniform'),('Comité adaptatif','adaptive')]:
        pick(name,lambda v:clean(v) and v[key] is not None and v[key]>.3,lambda v:(v[key],v['m30']))
    return selected
