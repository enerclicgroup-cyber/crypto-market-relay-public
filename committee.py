"""Six-role transparent review of existing signals. Pure, advisory, no orders.

Only the predeclared technical sceptic filter is eligible for historical
comparison. There is intentionally no LLM, broker, network or new data source.
"""
from collections import Counter
from urllib.parse import urlsplit
from common import C, finite, stamp

POLICY = 'committee-sceptic-v1'
TOP = 5


def numbers(row, *keys):
    try:
        return [finite(row[k]) for k in keys]
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def sceptic(a):
    """Fixed hypothesis, using only indicators from completed hourly candles.

    A volume anomaly alone is not confirmation. A stretched move is flagged
    only when both RSI and ATR-distance concur. No news or order-book data in
    the historical filter, and no inferred price from missing input.
    """
    vals = numbers(a, 'close', 'ema20', 'ema50', 'atr14', 'rsi14',
                   'change_4h_pct', 'volume_ratio_1h_vs_20h')
    if vals is None:
        return dict(avis='attendre', motifs=['INDICATEURS_MANQUANTS'])
    close, ema20, ema50, atr, rsi, momentum, volume = vals
    if min(close, ema20, ema50) <= 0 or atr < 0 or volume < 0 or not 0 <= rsi <= 100:
        return dict(avis='attendre', motifs=['INDICATEURS_INVALIDES'])
    reasons = []
    if volume >= 1.5 and (momentum <= 0 or close <= ema20):
        reasons.append('VOLUME_SANS_CONFIRMATION')
    if close <= ema20 <= ema50 and momentum <= 0:
        reasons.append('TENDANCE_ET_MOMENTUM_NEGATIFS')
    if atr > 0 and rsi >= 80 and close - ema20 > 2 * atr:
        reasons.append('EXTENSION_RSI_ATR')
    return dict(avis='passer' if reasons else 'aucune_objection_technique',
                motifs=reasons)


def news(symbol, ctx, t):
    """Inspect reported provenance; no assertion of independently verified news."""
    try:
        age = (t - stamp(ctx['genere_a'])).total_seconds()
        if not 0 <= age < C['context'] * 3600:
            return dict(statut='contexte_perime_ou_futur', preuves=[])
    except (KeyError, TypeError, ValueError, AttributeError):
        return dict(statut='aucun_contexte_date', preuves=[])
    flags = ctx.get('contexte')
    flag = flags.get(symbol) if isinstance(flags, dict) else None
    evidence = ctx.get('evidence')
    rows = evidence.get(symbol, []) if isinstance(evidence, dict) else []
    valid = []
    if isinstance(rows, list):
        for row in rows[:10]:
            try:
                url = row['url']
                parsed = urlsplit(url)
                if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
                    continue
                publication = stamp(row['published_at'])
                observation = stamp(row['observed_at'])
                if not publication <= observation <= t:
                    continue
                if (t - publication).total_seconds() > C['context'] * 3600:
                    continue
                if not isinstance(row['claim'], str) or not row['claim'].strip():
                    continue
                valid.append(dict(url=url[:600], published_at=publication.isoformat(),
                                  observed_at=observation.isoformat(), claim=row['claim'][:300]))
            except (KeyError, ValueError, TypeError, AttributeError):
                continue
    return dict(statut='declaration_sourcee_non_verifiee' if valid else
                'bonus_sans_preuve' if flag == 1 else 'aucun_catalyseur_documente',
                bonus_existant=flag == 1, preuves=valid[:2])


def trader(a):
    vals = numbers(a, 'bid', 'ask', 'atr14')
    if vals is None:
        return dict(statut='donnees_manquantes')
    bid, ask, atr = vals
    if not 0 < bid < ask or atr < 0:
        return dict(statut='donnees_invalides')
    fee, slip = C['fees']['realiste'], C['slip']
    entry = ask * (1 + slip)
    distance = entry * min(C['maxStop'], max(C['minStop'], C['atr'] * atr / entry))
    stop, target = entry - distance, entry + C['target'] * distance
    cost = entry * (1 + fee)
    # Indicative net cash flows per unit; stop/target are bid triggers.
    loss = cost - stop * (1 - slip) * (1 - fee)
    gain = target * (1 - slip) * (1 - fee) - cost
    return dict(statut='scenario_indicatif_non_executable',
                entree=entry, invalidation_bid=stop, objectif_bid=target,
                perte_nette_unitaire=loss, gain_net_unitaire=gain,
                ratio_net=gain/loss if loss > 0 else None,
                limites='hors gap et profondeur reelle; carnet frais et taille requis')


def risk_snapshot(s):
    """Read-only pre-entry snapshot after management of existing positions."""
    return dict(cash=s['cash_eur'], capital=s['capital_actuel_eur'],
                risque=s['risque_engage_eur'], perte=s['perte_quotidienne_eur'],
                symboles=[p['symbol'] for p in s['positions_ouvertes']],
                trial=not s['transactions'])


def risk(a, snapshot, outcome):
    if snapshot['trial']:
        cap = C['trialRisk']
    else:
        cap = C['risk'] if a['score'] >= C['full'] else C['small']
    cap = min(cap, C['riskCap'] - snapshot['risque'],
              C['dailyLoss'] - snapshot['perte'] - snapshot['risque'])
    reasons = []
    if snapshot['capital'] <= C['floor'] or snapshot['cash'] <= 0 or cap <= 0:
        reasons.append('BUDGET_RISQUE')
    if len(snapshot['symboles']) >= C['positions']:
        reasons.append('PLAFOND_POSITIONS')
    if a['symbol'] in snapshot['symboles']:
        reasons.append('POSITION_EXISTANTE')
    return dict(plafond_risque_indicatif_eur=max(0, cap),
                risque_engage_eur=snapshot['risque'], cash_eur=snapshot['cash'],
                nombre_positions=len(snapshot['symboles']), motifs=reasons,
                controle_moteur=outcome or 'non_teste')


def summary(ranked, ctx, t, snapshot, attempts, collected_end):
    """Evaluate every ranked candidate, persist compact detail and counts.

    Only top five and any purchased candidate receive detailed reports.
    Existing engine outcome, not committee opinion, defines executed trades.
    """
    attempt_map = dict(attempts)
    counts, objections = Counter(), Counter()
    details = []
    for i, a in enumerate(ranked):
        skeptic = sceptic(a)
        counts[skeptic['avis']] += 1
        objections.update(skeptic['motifs'])
        if i >= TOP and attempt_map.get(a['symbol']) != 'entree':
            continue
        vals = numbers(a, 'volume_ratio_1h_vs_20h', 'volume_eur_24h', 'spread')
        tech = numbers(a, 'close', 'ema20', 'ema50', 'rsi14', 'atr14', 'change_4h_pct')
        nb = news(a['symbol'], ctx, t)
        tr = trader(a)
        rk = risk(a, snapshot, attempt_map.get(a['symbol']))
        threshold = C['validation'] if snapshot['trial'] else C['half']
        recommendation = ('passer' if skeptic['avis'] == 'passer' or rk['motifs']
                          else 'attendre' if skeptic['avis'] == 'attendre'
                          or a['score'] < threshold or tr.get('ratio_net') is None
                          or tr['ratio_net'] <= 0
                          else 'examiner_carnet')
        details.append(dict(symbol=a['symbol'], score=a['score'],
            scanner=dict(volume_ratio=vals[0] if vals else None,
                         volume_eur_24h=vals[1] if vals else None,
                         spread=vals[2] if vals else None,
                         candle_end=a.get('last_candle_end_utc')),
            actualite=nb,
            technique=dict(zip(('close','ema20','ema50','rsi14','atr14','momentum_4h_pct'),tech))
                if tech else {'statut':'indicateurs_manquants'},
            figures=a.get('patterns', {'status':'unavailable', 'mode':'observation_only'}),
            horizons=a.get('horizon_observation',{'mode':'unavailable'}),
            trader=tr, risque=rk, sceptique=skeptic, avis=recommendation))
    return dict(version=POLICY, mode='observation_sans_effet_sur_ordres',
                date=t.isoformat(), collecte=collected_end, candidats=len(ranked),
                avis_sceptique=dict(counts), objections=dict(objections),
                tentatives_moteur=dict(Counter(v for _, v in attempts)),
                details=details)
