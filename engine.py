"""Public quotes only. All executions are simulated."""
import argparse
import copy
import math
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import scan
import committee
import trade_quality
import cloud_context
from common import C, UTC, dump, finite, publish, read, stamp

STATE = 'state/portfolio.json'
OPEN, CLOSED, CASH, NAV = 'positions_ouvertes','positions_fermees','cash_eur','capital_actuel_eur'
REAL, OPT = 'realiste','optimiste'
END = stamp(C['deadline']) if C['deadline'] else None
REVIEW = stamp(C['review_date']) if C.get('review_date') else None
LIMIT = 'LIMITE_RISQUE'


def require(condition):
    if not condition:
        raise ValueError('controle comptable')


def day(t):
    return t.astimezone(ZoneInfo('Europe/Paris')).date()


def mark(s,t):
    s[NAV] = s[CASH] + sum(p['bid']*p['q'] for p in s[OPEN])
    s['risque_engage_eur'] = sum(p['risk'] for p in s[OPEN])
    s['pnl_realise_eur'] = sum(p['net'] for p in s[CLOSED])
    s['pnl_latent_eur'] = s[NAV]-C['capital']-s['pnl_realise_eur']
    s['performance_pct'] = 100*(s[NAV]/C['capital']-1)
    s['perte_quotidienne_eur'] = sum(max(0,-p['net']) for p in s[CLOSED] if day(stamp(p['exit']))==day(t))


def audit(s):
    dump(s)
    require(s['capital_initial_eur']==C['capital'] and s[CASH]>=0 and len(s[OPEN])<=C['positions'])
    tx = s['transactions']
    require(len({x['id'] for x in tx})==len(tx)==len(s[OPEN])+2*len(s[CLOSED]))
    def equal(a,b):
        require(abs(finite(a)-finite(b)) < 1e-7)
    equal(s['frais_cumules_eur'],sum(x['fee'] for x in tx))
    equal(s[CASH],C['capital']+sum(x['flow'] for x in tx))
    for x in tx:
        require(x['side'] in ('buy','sell') and x['q']>0 and x['price']>0 and x['fee']>=0)
        equal(x['flow'],x['price']*x['q']*(-1 if x['side']=='buy' else 1)-x['fee'])
        equal(x['fee'],x['price']*x['q']*x['rate'])
    require(len({p['symbol'] for p in s[OPEN]})==len(s[OPEN]))
    require(len({p['id'] for p in s[OPEN]+s[CLOSED]})==len(s[OPEN])+len(s[CLOSED]))
    require(len({p['sell'] for p in s[CLOSED]})==len(s[CLOSED]))
    ledger = {x['id']:x for x in tx}
    for p in s[OPEN]+s[CLOSED]:
        require(p['q']>0 and p['bid']>0 and 0<p['risk']<=C['risk']+1e-8)
        buy = ledger[p['id']]
        equal(p['flow'],buy['flow'])
        require(p['platform'] in ('kraken_public','coinbase_fallback'))
        require(('exit' in p)==(p in s[CLOSED]))
        equal(p['q'],buy['q'])
        equal(p['entry'],buy['price'])
        require(buy['side']=='buy' and p['symbol']==buy['symbol'] and 0<p['stop']<p['target'] and p['entry']<p['target'])
        changes=p.get('protection_adjustments',[])
        require(isinstance(changes,list) and len(changes)<=2)
        last_target=p['entry']+C['target']*p['distance']
        last_stop=p['entry']-p['distance']
        for adj in changes:
            require(adj['old_stop']>=last_stop-1e-8 and adj['new_stop']>=adj['old_stop'])
            equal(adj['old_target'],last_target)
            require(adj['new_target']>last_target and adj['new_stop']<adj['bid']<adj['old_target'])
            require(stamp(p['date'])<=stamp(adj['date']) and stamp(adj['candle_end'])<=stamp(adj['date']))
            last_stop,last_target=adj['new_stop'],adj['new_target']
        if changes:
            equal(p['target'],last_target)
            require(p['stop']>=last_stop)
        else:
            require(p['stop']<=p['entry']+1e-8)
        if 'hold_until_utc' in p:
            require(p.get('horizon_policy')=='v1_experimental')
            require(p.get('horizon') in ('tres_court_terme','court_terme','swing_experimental','deux_semaines_experimental','long_terme_experimental'))
            require(p.get('horizon_hours') in (6,C['hours'],168,336,720))
            until=stamp(p['hold_until_utc'])
            require(stamp(p['date'])<until<=stamp(p['date'])+timedelta(hours=p['horizon_hours']))
            if END is not None: require(until<=END)
        if 'exit' in p:
            sell = ledger[p['sell']]
            require(sell['side']=='sell' and sell['symbol']==p['symbol'])
            equal(p['q'],sell['q'])
            equal(p['net'],buy['flow']+sell['flow'])
    expected = copy.deepcopy(s)
    mark(expected,stamp(s['date']))
    for k in (NAV,'risque_engage_eur','pnl_realise_eur','pnl_latent_eur','performance_pct','perte_quotidienne_eur'):
        equal(s[k],expected[k])
    require(s['risque_engage_eur']<=C['riskCap']+1e-8)


def book(p):
    key = p['key']
    require(re.fullmatch('[A-Za-z0-9._-]+',key))
    if p['platform']=='coinbase_fallback':
        raw = scan.coin('/'+key+'/book?level=2')
    else:
        require(p['platform']=='kraken_public')
        raw = next(iter(scan.fetch_result(f"{scan.KRAKEN}Depth?pair={key}&count={C['levels']}").values()))
    observed = datetime.now(UTC)
    # A Kraken level update is a freshness proxy, never a snapshot timestamp.
    # This is the explicitly permitted Kraken heuristic; timestamps from a
    # Coinbase ticker do not certify its order book.
    try:
        if p['platform']=='kraken_public':
            latest = max(finite(row[2]) for side in ('bids','asks') for row in raw[side][:C['levels']])
            age = observed.timestamp()-latest
            limit = 60
            semantics = 'latest_level_update_proxy'
        else:
            latest = stamp(raw['time']).timestamp()
            age = observed.timestamp()-latest
            limit = 900
            semantics = 'book_timestamp'
        if not 0 <= age <= limit:
            raise ValueError('DONNEE_PERIMEE')
    except (KeyError,IndexError,TypeError,ValueError,AttributeError) as exc:
        raise ValueError('DONNEE_PERIMEE') from exc
    return dict(raw,_relay_observation=dict(symbol=p['symbol'],platform=p['platform'],
                observed_at=observed.isoformat(),timestamp=latest,age_s=age,semantics=semantics))


def levels(raw):
    result = []
    for side in ('bids','asks'):
        rows = [(finite(r[0]),finite(r[1])) for r in raw[side][:C['levels']]]
        if not rows or any(min(r)<=0 for r in rows) or rows!=sorted(rows,key=lambda r:r[0],reverse=side=='bids'):
            raise ValueError('book')
        result.append(rows)
    require(result[0][0][0]<result[1][0][0])
    return result


def walk(rows,q):
    left = q
    total = 0
    for price,qty in rows:
        take = min(qty,left)
        total += take*price
        left -= take
        if left<=0:
            return total/q
    raise ValueError('LIQUIDITE')


def trade(s,p,t,side,rows,mid,mode):
    sign = 1 if side=='buy' else -1
    q = p['q']
    prices = {REAL:walk(rows,q)*(1+sign*C['slip']),OPT:rows[0][0]}
    costs = {k:q*((v-mid)*sign+v*C['fees'][k]) for k,v in prices.items()}
    price = prices[mode]
    fee = price*q*C['fees'][mode]
    flow = -sign*q*price-fee
    x = dict(id=s['decision_id']+'-'+str(len(s['transactions'])),symbol=p['symbol'],
             date=t.isoformat(),side=side,q=q,price=price,rate=C['fees'][mode],fee=fee,flow=flow,costs=costs)
    s['transactions'].append(x)
    s[CASH] += flow
    s['frais_cumules_eur'] += fee
    return x


def horizon_plan(a,t):
    """Experimental maximum holding horizon for NEW paper positions only.
    The existing stop, target, sizing and risk ceilings never change.
    A later review may exit earlier; no assumed fill at the time limit.
    """
    default=float(C['hours'])
    label='court_terme'
    hours=default
    evidence=a.get('horizon_observation')
    try:
        age=(t-stamp(a['last_candle_end_utc'])).total_seconds()
        if (isinstance(evidence,dict) and evidence.get('mode')=='experimental_observation'
                and 0<=age<=7200 and not a.get('bear',False)):
            if (evidence.get('swing_aligned') is True and evidence.get('hours_history',0)>=96
                    and finite(evidence['change_96h_pct'])>0 and a['score']>=C['full']):
                label,hours='swing_experimental',168
                if evidence.get('trend_28d_aligned') is True and evidence.get('hours_history',0)>=672:
                    label,hours='long_terme_experimental',720
                elif evidence.get('trend_14d_aligned') is True and evidence.get('hours_history',0)>=336:
                    label,hours='deux_semaines_experimental',336
            elif evidence.get('short_breakout') is True:
                label,hours='tres_court_terme',6
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        pass
    until=t+timedelta(hours=hours)
    if END is not None: until=min(until,END-timedelta(hours=1))
    if until<=t:
        return None
    return dict(horizon=label,horizon_hours=hours,hold_until_utc=until.isoformat(),
                horizon_policy='v1_experimental',horizon_capped=until<t+timedelta(hours=hours))


def enter(s,a,t,get,mode=REAL,horizon_enabled=False):
    score = a['score']
    if a['symbol'] in scan.STABLES or a['symbol'] in scan.WRAPPED:
        return 'ACTIF_EXCLU'
    trial = not s['transactions']
    if score < (C['validation'] if trial else C['half']):
        return 'SCORE_INSUFFISANT'
    if ((END is not None and t>=END) or s[NAV]<=C['floor'] or len(s[OPEN])>=C['positions']
        or s['perte_quotidienne_eur']>=C['dailyLoss']
        or any(p['symbol']==a['symbol'] for p in s[OPEN])
        or sum(x['side']=='buy' and day(stamp(x['date']))==day(t) for x in s['transactions'])>=C['daily']
        or any(p['symbol']==a['symbol'] and
               (t-stamp(p['exit'])).total_seconds()<3600*C['cooldown'] for p in s[CLOSED])):
        return LIMIT
    try:
        bids,asks = get(a)
    except (OSError,ValueError,TypeError,KeyError,IndexError,StopIteration) as exc:
        # A failed market-data read rejects this candidate, not the next one.
        return 'DONNEE_PERIMEE' if str(exc)=='DONNEE_PERIMEE' else 'SOURCE_INDISPONIBLE'
    observed = getattr(get,'observed_at',None)
    if observed is not None:
        t = observed
        if END is not None and t>=END:
            return LIMIT
        mark(s,t)
        if s['perte_quotidienne_eur']>=C['dailyLoss']:
            return LIMIT
    bid,ask = bids[0][0],asks[0][0]
    spread = ask/bid-1
    if spread>C['maxSpread']:
        return 'SPREAD'
    risk = C['trialRisk'] if trial else C['risk' if score>=C['full'] else 'small']
    risk = min(risk,C['riskCap']-s['risque_engage_eur'],C['dailyLoss']-s['perte_quotidienne_eur']-s['risque_engage_eur'])
    if risk<=0:
        return LIMIT
    fee = C['fees'][mode]
    slip = C['slip'] if mode==REAL else 0
    atr = finite(a['atr14'])
    require(atr>=0)
    def distance(price):
        return min(C['maxStop'],max(C['minStop'],C['atr']*atr/price))
    # Bound entry VWAP within the depth band, then refine at actual size.
    budget = min(C['weight']*s[NAV],s[CASH]/(1+fee),C['trial'] if trial else s[NAV])
    scale = C['bearSize'] if a['bear'] else 1
    require(0<=int(a['lot_decimals'])<=18 and finite(a['ordermin'])>0 and finite(a['costmin'])>=0)
    unit = 10**int(a['lot_decimals'])
    price = ask*(1+slip)
    def size(price):
        cost = distance(price)+spread+2*(fee+slip)+max(0,price/ask-1-slip)
        return math.floor(min(budget,risk/cost)*scale/price*unit)/unit
    q = size(price)
    if not q:
        return 'MINIMUM_ORDRE'
    if finite(a['volume_eur_24h']) < C['volumeFactor']*q*price:
        return 'LIQUIDITE'
    for side in (asks,bids):
        if sum(v*n for v,n in side if abs(v/side[0][0]-1)<=C['band'])<C['depth']*q*price:
            return 'LIQUIDITE'
    if mode==REAL:
        price = walk(asks,q)*(1+slip)
        q = min(q,size(price))
    if not q or q<finite(a['ordermin']) or q*ask<finite(a['costmin']):
        return 'MINIMUM_ORDRE'
    plan=horizon_plan(a,t) if horizon_enabled else {}
    if plan is None: return LIMIT
    p = dict(symbol=a['symbol'],platform=a['platform'],key=a['key'],q=q,bid=bid,
             date=t.isoformat(),score=score,type='validation' if trial else 'standard')
    x = trade(s,p,t,'buy',asks,(ask+bid)/2,mode)
    price = x['price']
    d = price*distance(price)
    used = q*(d+price*(spread+2*(fee+slip)+max(0,price/ask-1-slip)))
    require(used<=risk+1e-7 and price*q<=budget+1e-7)
    p.update(id=x['id'],entry=price,stop=price-d,target=price+C['target']*d,
             distance=d,risk=used,flow=x['flow'],costs=x['costs'])
    p.update(plan)
    s[OPEN].append(p)
    mark(s,t)
    return 'entree'


def ratchet(p,bid,ask,t,signal,mode):
    """Raise both TP and protective SL prospectively, never after old TP was touched.
    Requires a fresh aligned closed-candle signal and live price near the old TP.
    Two moves maximum, 4R ceiling, original EUR allocation remains reserved.
    """
    if not isinstance(signal,dict) or mode!=REAL: return None
    changes=p.get('protection_adjustments',[])
    if len(changes)>=2: return None
    try:
        age=(t-stamp(signal['last_candle_end_utc'])).total_seconds()
        close,ema20,ema50,vol,mom=[finite(signal[k]) for k in
            ('close','ema20','ema50','volume_ratio_1h_vs_20h','change_4h_pct')]
        if (not 0<=age<=7200 or signal.get('symbol')!=p['symbol']
                or signal.get('score_code',0)<C['full'] or signal.get('excluded_pump',True)
                or not close>ema20>ema50 or mom<=0 or vol<1.5
                or not 0<bid<ask or ask/bid-1>C['maxSpread']):
            return None
        d=finite(p['distance'])
        if d<=0 or not p['entry']+1.5*d<=bid<p['target'] or bid<p['target']-.5*d:
            return None
        # Bid trigger at net breakeven, including actual entry flow and expected exit fees/slip.
        net_be=(-p['flow'])/(p['q']*(1-C['slip'])*(1-C['fees'][mode]))
        stop=max(p['stop'],net_be,p['entry']+.5*d,bid-d)
        target=min(p['target']+d,p['entry']+4*d)
        if not p['stop']<stop<bid or target<=p['target']:
            return None
        adj=dict(date=t.isoformat(),candle_end=signal['last_candle_end_utc'],bid=bid,
                 old_stop=p['stop'],new_stop=stop,old_target=p['target'],new_target=target,
                 reason='momentum_confirme_protection_gain',symbol=p['symbol'])
        p.update(stop=stop,target=target,protection_adjustments=changes+[adj])
        return adj
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
        return None


def manage(s,p,t,quotes,mode=REAL,bar=None,signal=None):
    bids,asks = quotes
    bid = bids[0][0]
    low,high,close = bar or (bid,bid,bid)
    p['bid'] = close
    p['observed'] = t.isoformat()
    reason = None
    if bid<=p['stop'] or low<=p['stop']:
        reason = 'stop'
        bid = min(bid,p['stop'])
    elif high>=p['target']:
        reason = 'objectif'
        bid = max(bid,p['target'])
    elif (t>=stamp(p['hold_until_utc']) if 'hold_until_utc' in p else
          (t-stamp(p['date'])).total_seconds()>=3600*C['hours']):
        reason = 'temps'
    elif bar is None:
        adjustment=ratchet(p,bid,asks[0][0],t,signal,mode)
        if adjustment is not None:
            mark(s,t)
            return adjustment
        if high>=p['entry']+C['breakEven']*p['distance']:
            p['stop'] = max(p['stop'],p['entry'])
    elif high>=p['entry']+C['breakEven']*p['distance']:
        p['stop'] = max(p['stop'],p['entry'])
    if reason:
        if bar:
            asks = [(bid*asks[0][0]/bids[0][0],p['q'])]
            bids = [(bid,p['q'])]
        x = trade(s,p,t,'sell',bids,(bid+asks[0][0])/2,mode)
        net = p['flow']+x['flow']
        costs = {k:p['costs'][k]+x['costs'][k] for k in C['fees']}
        p.update(exit=t.isoformat(),sell=x['id'],reason=reason,net=net,
                 results={k:net+costs[mode]-v for k,v in costs.items()})
        s[OPEN].remove(p)
        s[CLOSED].append(p)
    mark(s,t)


def optional(path):
    try:
        return read(path)
    except (OSError,ValueError):
        return {}


def fresh(obj,key,t,hours):
    try:
        return 0<=(t-stamp(obj[key])).total_seconds()<=hours*3600
    except (ValueError,TypeError,KeyError,AttributeError):
        return False


def decide(s,t,packet,ctx,get,allow,refresh=None):
    audit(s)
    require(int(s['version'][1:])>=43)
    slot = t.replace(second=0,microsecond=0).isoformat()
    if s.get('slot')==slot or s.get('final') or ((END is None or t<END) and
            s.get('run_id') and s.get('run_id')==getattr(get,'run_id',None)):
        return None
    require(t>stamp(s['date']))
    require(s['version'].startswith('V') and s['version'][1:].isdigit())
    version = 'V'+str(int(s['version'][1:])+1)
    s.update(precedente=s['version'],version=version,date=t.isoformat(),slot=slot,
             decision_id=t.strftime('D-%Y%m%d-%H%M%S-')+version,controle_comptable='valide',
             echeance=C['deadline'],date_bilan_intermediaire=C.get('review_date'))
    s['run_id'] = getattr(get,'run_id',None)
    s.pop('note',None)
    before = len(s['transactions'])
    mark(s,t)
    adjustments=[]
    if END is None or t<END:
        for p in list(s[OPEN]):
            quotes = get(p)
            observed_at=getattr(get,'observed_at',None) or t
            signal=None
            if (fresh(packet,'collected_end',observed_at,C['fresh'])
                    and packet.get('source')==p['platform']):
                signal=next((a for a in packet.get('candidates',[])
                             if a.get('symbol')==p['symbol'] and a.get('key')==p['key']),None)
            adj=manage(s,p,observed_at,quotes,signal=signal)
            if adj: adjustments.append(adj)
    result = dict(date=s['date'],id=s['decision_id'],best=None,btc=None,code=None)
    if adjustments: result['ajustements_protection']=adjustments
    if END is not None and t>=END:
        s['final'] = True
        result['btc'] = s.get('last_btc')
        result['valorisation'] = s.get('last_market_date')
        result['decision'] = 'bilan'
    else:
        scan_error=None
        if not fresh(packet,'collected_end',t,C['fresh']):
            if refresh:
                try:
                    packet = refresh()
                    if not fresh(packet,'collected_end',datetime.now(UTC),C['fresh']):
                        scan_error='DONNEE_PERIMEE'
                except (OSError,ValueError,TypeError,KeyError,IndexError,StopIteration):
                    scan_error='SOURCE_INDISPONIBLE'
            elif s[OPEN] or len(s['transactions'])>before:
                scan_error='DONNEE_PERIMEE'
            else:
                raise ValueError('DONNEE_PERIMEE')
        if scan_error is None:
            try:
                items=packet['candidates']
                btc=next(a for a in items if a['symbol']=='BTC')
                if (packet['source'] not in ('kraken_public','coinbase_fallback')
                        or finite(btc['bid'])<=0):
                    raise ValueError('invalid scan')
                for a in items:
                    if not (0<=finite(a['score_code'])<=9 and finite(a['volume_eur_24h'])>=C['minVolume']):
                        raise ValueError('invalid candidate')
                    if type(a['excluded_pump']) is not bool: raise ValueError('invalid pump flag')
                for k in ('close','ema50','change_24h_pct'): finite(btc[k])
            except (KeyError,ValueError,TypeError,IndexError,StopIteration):
                scan_error='SOURCE_INDISPONIBLE'
        # A price-verified exit or mark must not be discarded because the
        # independent candidate scan failed. Never rank the obsolete packet.
        if scan_error:
            result.update(code=scan_error,decision='abstention',scan_status='unavailable')
            counts=s['compteur_abstentions']
            counts[scan_error]=counts.get(scan_error,0)+1
        else:
            items = packet['candidates']
            btc = next(a for a in items if a['symbol']=='BTC')
            result['btc'] = finite(btc['bid'])
            require(result['btc']>0)
            s['last_btc'] = result['btc']
            s['last_market_date'] = packet['collected_end']
            bear = btc['close']<btc['ema50'] and btc['change_24h_pct']<C['bear']
            context = ctx['contexte'] if (fresh(ctx,'genere_a',t,C['context']) and
                      (t-stamp(ctx['genere_a'])).total_seconds()<3600*C['context']
                      and isinstance(ctx.get('contexte'),dict)) else {}
            ranked = []
            for a in items:
                require(0<=a['score_code']<=9 and a['volume_eur_24h']>=C['minVolume'])
                if a['excluded_pump']:
                    continue
                score = a['score_code']+int(context.get(a['symbol'])==1)
                ranked.append(dict(a,platform=packet['source'],score=score,bear=bear))
            ranked.sort(key=lambda a:(-a['score'],-a['volume_eur_24h']))
            if ranked:
                result['best'] = [ranked[0]['symbol'],ranked[0]['score']]
            # Snapshot before entering anything; committee sees only the same data.
            pre_entry = committee.risk_snapshot(s)
            attempts = []
            status = 'surveillance'
            if allow:
                status = 'SCORE_INSUFFISANT'
                for i,a in enumerate(ranked):
                    attempt = enter(s,a,t,get,horizon_enabled=True)
                    attempts.append((a['symbol'],attempt))
                    if attempt!='entree':
                        result.setdefault('refus',[]).append([a['symbol'],attempt])
                    if i==0 or attempt=='entree':
                        status = attempt
                    if attempt in ('entree','SCORE_INSUFFISANT'):
                        break
                if status!='entree':
                    counts = s['compteur_abstentions']
                    counts[status] = counts.get(status,0)+1
                    result['code'] = status
                    status = 'abstention'
            result['decision'] = status
            try:
                # Advisory only, no extra market reads. Diagnostic failure must not
                # alter or block the existing simulated engine/accounting.
                result['committee'] = committee.summary(
                    ranked,ctx,max(t,stamp(packet['collected_end'])),pre_entry,
                    attempts,packet['collected_end'])
                dump(result['committee'])  # reject non-finite diagnostics now
            except Exception as exc:
                result['committee'] = dict(version=committee.POLICY,
                    mode='observation_sans_effet_sur_ordres', erreur=type(exc).__name__)
            try:
                result['quality']=trade_quality.summary(ranked,btc,attempts,s[OPEN])
                dump(result['quality'])
            except Exception:
                result['quality']={'mode':'observation_only','status':'unavailable'}
    result['operations'] = s['transactions'][before:]
    if result['operations'] and result['decision']!='entree':
        result['decision'] = 'sortie'
    observed = getattr(get,'observed_at',None)
    if observed is not None and observed>t:
        s['date'] = result['date'] = observed.isoformat()
        mark(s,observed)
    if REVIEW is not None and stamp(s['date'])>=REVIEW and not s.get('bilan_intermediaire'):
        checkpoint=dict(planned_at=REVIEW.isoformat(),observed_at=s['date'],version=s['version'],
                        decision_id=s['decision_id'],capital_eur=s[NAV],cash_eur=s[CASH],
                        pnl_realise_eur=s['pnl_realise_eur'],pnl_latent_eur=s['pnl_latent_eur'],
                        frais_eur=s['frais_cumules_eur'],positions=len(s[OPEN]),transactions=len(s['transactions']),
                        note='Bilan intermédiaire au premier relevé effectué, pas une liquidation ni un arrêt.')
        s['bilan_intermediaire']=checkpoint
        result['bilan_intermediaire']=checkpoint
    s['evenement'] = result['decision']
    s['sources_valorisation'] = [dict(symbol=p['symbol'],platform=p['platform'],bid=p['bid'],
                                        date=p.get('observed',s['date'])) for p in s[OPEN]]
    audit(s)
    return result


def execute(dry=False,replay=None,scheduled=False):
    import json
    from metrics import reports,previous
    start = time.monotonic()
    t = datetime.now(UTC)
    log = 'data/journal.jsonl'
    files = {}
    code = 'ETAT_ILLISIBLE'
    failed = False
    try:
        if replay:
            t = stamp(replay['date'])
            s = copy.deepcopy(replay['state'])
            packet,ctx = replay['scan'],replay.get('context',{})
            get = lambda p: levels(replay['books'][p['key']])
        else:
            s = read(STATE)
            packet,ctx = optional('data/scan.json'),optional('data/context.json')
            observations = []
            def get(p):
                raw = book(p)
                quotes = levels(raw)
                if END is not None and t<END<=datetime.now(UTC):
                    raise ValueError('DONNEE_PERIMEE')
                if '_relay_observation' in raw:
                    meta = raw['_relay_observation']
                    observations.append(meta)
                    get.observed_at = stamp(meta['observed_at'])
                return quotes
            import os
            get.run_id = os.environ.get('GITHUB_RUN_ID')
        audit(s)
        code = 'SOURCE_INDISPONIBLE'
        def refresh():
            packet = scan.collect()
            if fresh(packet,'collected_end',datetime.now(UTC),C['fresh']):
                files['data/scan.json'] = scan.serialize(packet)
            return packet
        # GitHub schedules can arrive late; every actual pass may attempt
        # a prospective entry, with all strategy/accounting checks unchanged.
        minute_context=None
        if scheduled and not dry and not replay and (END is None or t<END):
            # Advisory only; transport failure cannot block the engine.
            try: minute_context=cloud_context.read(t)
            except Exception: minute_context={'status':'unavailable','execution_eligible':False}
        event = decide(s,t,packet,ctx,get,True,None if replay else refresh)
        if not event:
            print('déjà traité')
            return True
        if minute_context is not None:
            try:
                symbols=[a['symbol'] for a in event.get('committee',{}).get('details',[])]
                symbols += [p['symbol'] for p in s[OPEN]]
                if event.get('best'): symbols.append(event['best'][0])
                observation=cloud_context.compare(minute_context,symbols,stamp(event['date']))
                dump(observation)
                event['cloud_minute']=observation
            except Exception:
                event['cloud_minute']={'status':'unverified','execution_eligible':False}
        latest = replay.get('latest',{}) if replay else optional('data/latest.json')
        event['latest_fresh'] = fresh(latest,'collected_end',t,C['fresh'])
        if not replay:
            event['book_observations'] = observations
        event['positions'] = s[OPEN]
        if not dry and not replay:
            files.update(reports(s,event,event['btc']))
            if 'committee' in event:
                files['data/committee.json'] = dump(dict(event['committee'],decision_id=event['id']))
            files[STATE] = dump(s)
    except Exception as exc:
        failed = True
        files = {}
        if str(exc)=='controle comptable':
            code = 'ETAT_ILLISIBLE'
        elif str(exc) in ('LIQUIDITE','DONNEE_PERIMEE'):
            code = str(exc)
        event = dict(date=t.isoformat(),decision='abstention',code=code,error=type(exc).__name__,best=None)
    if not dry and not replay:
        import os
        event.update(trigger=os.getenv('GITHUB_EVENT_NAME','local'),
                     run_id=os.getenv('GITHUB_RUN_ID'), cron=os.getenv('RELAY_CRON') or None)
    event['duration_s'] = round(time.monotonic()-start,4)
    print(dump(event))
    if not dry and not replay:
        line = json.dumps(event,allow_nan=False,ensure_ascii=False)+'\n'
        publish({log:previous(log)+line,**files})
    return not failed


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--scheduled',action='store_true')
    parser.add_argument('--replay')
    args = parser.parse_args()
    raise SystemExit(0 if execute(args.dry_run,read(args.replay) if args.replay else None,args.scheduled) else 1)
