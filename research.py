"""Experimental, read-only ML research. No model is consumed by engine.py.

The predeclared hypothesis is a profitable one-hour EUR spot round trip.
A fixed logistic filter is compared with the same historical engine.
"""
import argparse
import math
from datetime import datetime, timedelta
from pathlib import Path
import backtest
from common import C, UTC, dump, finite, read, stamp

POLICY = 'logistic-hour-net-v1'
THRESHOLD = .55
HORIZON = timedelta(hours=1)
FEATURES = ('close_ema20','ema20_ema50','rsi14','atr_rel',
            'momentum_4h','momentum_24h','log_volume_ratio','btc_bear')
OUTPUT = Path('research-output')
MIN_HOURS = 60
MIN_CLASS = 30


def features(a, t):
    """Only indicators from the last completed candle. Never read a current bar."""
    try:
        if stamp(a['last_candle_end_utc']) != t:
            return None
        close, e20, e50, rsi, atr, m4, m24, vol = [finite(a[k]) for k in (
            'close','ema20','ema50','rsi14','atr14','change_4h_pct',
            'change_24h_pct','volume_ratio_1h_vs_20h')]
        if min(close,e20,e50)<=0 or not 0<=rsi<=100 or min(atr,vol)<0:
            return None
        if not isinstance(a['bear'],bool):
            return None
        x = [close/e20-1,e20/e50-1,rsi/100,atr/close,
             m4/100,m24/100,math.log1p(vol),int(a['bear'])]
        return x if all(map(math.isfinite,x)) else None
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
        return None


def label(bar):
    """Proxy label: buy at the hour open, sell at its close, all simulated costs."""
    try:
        o,h,l,c,half = map(finite,bar)
        if not (0<l<=min(o,c)<=max(o,c)<=h and 0<=half<1):
            return None
        fee, slip = C['fees']['realiste'], C['slip']
        cost = o*(1+half)*(1+slip)*(1+fee)
        proceeds = c*(1-half)*(1-slip)*(1-fee)
        return int(proceeds>cost)
    except (ValueError,TypeError,OverflowError):
        return None


def split(frames):
    """Group all assets by hour; purge label windows touching either boundary."""
    if len(frames)<5 or any(f[0].tzinfo is None for f in frames):
        raise ValueError('fenetres insuffisantes')
    if any(b[0]-a[0]!=HORIZON for a,b in zip(frames,frames[1:])):
        raise ValueError('heures non consecutives ou dupliquees')
    a,b = len(frames)*3//5,len(frames)*4//5
    validation,test = frames[a:b],frames[b:]
    train = [f for f in frames[:a] if f[0]+HORIZON<validation[0][0]]
    validation = [f for f in validation if f[0]+HORIZON<test[0][0]]
    return train,validation,test


def samples(frames):
    X,y,keys = [],[],[]
    skipped = 0
    for t,signals,bars in frames:
        used=set()
        for a in signals:
            sym = a['symbol']
            if sym in used:
                raise ValueError('symbole duplique')
            used.add(sym)
            x, outcome = features(a,t),label(bars.get(sym))
            if x is None or outcome is None:
                skipped += 1
                continue
            X.append(x); y.append(outcome); keys.append((t,sym))
    return X,y,keys,skipped


def sample_summary(data):
    _,y,keys,skipped=data
    hours=sorted({t for t,_ in keys})
    return dict(samples=len(y),positifs=sum(y),negatifs=len(y)-sum(y),
                heures=len(hours),ignores=skipped,
                premier=hours[0].isoformat() if hours else None,
                dernier=hours[-1].isoformat() if hours else None)


def fit(data):
    """Scaler and classifier are fitted strictly on training rows."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    X,y,_,_=data
    model=make_pipeline(StandardScaler(),
        LogisticRegression(C=1.0,solver='lbfgs',max_iter=1000,random_state=0))
    model.fit(X,y)
    return model


def filtered_frames(frames, model):
    # Prediction uses no labels, no OHLC of the execution hour, no future bars.
    xs,keys=[],[]
    for t,signals,_ in frames:
        for a in signals:
            x=features(a,t)
            if x is not None:
                xs.append(x); keys.append((t,a['symbol']))
    p=model.predict_proba(xs)[:,1] if xs else []
    accepted={key for key,prob in zip(keys,p) if float(prob)>=THRESHOLD}
    return [(t,[a for a in signals if (t,a['symbol']) in accepted],bars)
            for t,signals,bars in frames]


def diagnostic(data,model,train_rate):
    from sklearn.metrics import brier_score_loss, roc_auc_score
    X,y,_,_=data
    if not y:
        return dict(statut='donnees_manquantes')
    p=[float(x) for x in model.predict_proba(X)[:,1]]
    selected=[actual for actual,prob in zip(y,p) if prob>=THRESHOLD]
    return dict(brier=float(brier_score_loss(y,p)),
                brier_constante_apprentissage=float(brier_score_loss(y,[train_rate]*len(y))),
                auc=float(roc_auc_score(y,p)) if len(set(y))==2 else None,
                couverture=len(selected)/len(y),
                precision=sum(selected)/len(selected) if selected else None,
                signaux=len(selected))


def run(frames):
    import sklearn
    report=dict(version=POLICY,mode='recherche_sans_execution',
        execution_eligible=False, seuil_fixe=THRESHOLD,
        features=list(FEATURES), sklearn=sklearn.__version__,
        cible='rentabilite nette achat ouverture / vente cloture dans une heure',
        methode='60/20/20 chronologique par heure; purge 1 h; apprentissage seul; seuil fixe',
        limites=['liste des paires et spread observes aujourd hui',
                 'carnets historiques indisponibles, profondeur supposee',
                 'cible 1 h differente des sorties du moteur',
                 'fenetres historiques chevauchantes entre recherches quotidiennes, pas de test prospectif',
                 'absence de correction globale des essais; pas de selection ni deploiement automatique'])
    train,valid,test=split(frames)
    parts={name:samples(f) for name,f in [('apprentissage',train),('validation',valid),('test',test)]}
    report['donnees']={name:sample_summary(d) for name,d in parts.items()}
    tr=report['donnees']['apprentissage']
    if (tr['heures']<MIN_HOURS or min(tr['positifs'],tr['negatifs'])<MIN_CLASS
        or any(report['donnees'][name]['heures']<30 for name in ('validation','test'))):
        report['statut']='non_concluant_donnees_insuffisantes'
        return report
    model=fit(parts['apprentissage'])
    train_rate=tr['positifs']/tr['samples']
    report['comparaison']={}
    for name,subset in [('validation',valid),('test',test)]:
        base=backtest.simulate(subset,backtest.e.REAL,C['validation'])
        ml=backtest.simulate(filtered_frames(subset,model),backtest.e.REAL,C['validation'])
        report['comparaison'][name]=dict(
            classification=diagnostic(parts[name],model,train_rate),
            reference=base,filtre_ml=ml,delta_net_eur=ml['net']-base['net'])
    report['statut']='diagnostic_historique_uniquement'
    return report


def markdown(report):
    lines=['# Recherche ML expérimentale','',f"Statut : {report['statut']}",
           '', 'Aucune opération, ni recommandation live.']
    if report.get('erreur'):
        lines+=['', 'Erreur : '+report['erreur']]
    for name,d in report.get('donnees',{}).items():
        lines+=['',f"- {name} : {d['samples']} exemples, {d['heures']} heures, {d['positifs']} positives."]
    if report.get('comparaison'):
        lines+=['','| Fenêtre | Stratégie | Trades | Net € | R | Drawdown % | Sharpe/h |',
                  '|---|---|---:|---:|---:|---:|---:|']
        for name,c in report['comparaison'].items():
            for strategy in ('reference','filtre_ml'):
                m=c[strategy]
                lines+=[f"| {name} | {strategy} | {m['trades']} | {m['net']:.2f} | {m['R']} | {m['drawdown_pct']} | {m['risk_adjusted']['sharpe']} |"]
            lines+= [f"| {name} | Δ net ML − référence | | {c['delta_net_eur']:.2f} | | | |"]
    lines+=['','Limites :']+['- '+v for v in report.get('limites',[])]
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--history',help='historique JSON fourni, lecture uniquement')
    parser.add_argument('--as-of',help='borne ISO avec fuseau, sinon heure UTC actuelle')
    parser.add_argument('--scheduled',action='store_true')
    args=parser.parse_args()
    failed=False
    try:
        now=datetime.now(UTC)
        if args.scheduled and C['deadline'] and now>=stamp(C['deadline']):
            report=dict(statut='echeance_atteinte',execution_eligible=False)
        else:
            at=stamp(args.as_of) if args.as_of else now
            if at>now:
                raise ValueError('borne future')
            pool=read(args.history) if args.history else backtest.download()
            report=run(backtest.prepare(pool,at.timestamp()))
            report['borne']=at.isoformat()
            report['source']='fichier fourni' if args.history else 'Kraken API publique'
    except Exception as exc:
        failed=True
        report=dict(version=POLICY,statut='recherche_indisponible',execution_eligible=False,
                    erreur=type(exc).__name__)
    report['genere_a']=datetime.now(UTC).isoformat()
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT/'research.json').write_text(dump(report),encoding='utf-8')
    (OUTPUT/'REPORT.md').write_text(markdown(report),encoding='utf-8')
    print(report['statut'])
    return int(failed)


if __name__=='__main__':
    raise SystemExit(main())
