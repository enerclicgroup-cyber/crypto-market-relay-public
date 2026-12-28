"""Cost, structure and regime diagnostics; never change the trading score."""
from common import C, finite
import candle_patterns as cp


def regime(a):
    try:
        close,fast,slow,mom=(finite(a[k]) for k in ('close','ema20','ema50','change_24h_pct'))
        if min(close,fast,slow)<=0: return 'unknown'
        if close>fast>slow and mom>0: return 'up'
        if close<fast<slow and mom<0: return 'down'
        return 'mixed'
    except (KeyError,ValueError,TypeError):
        return 'unknown'


def economics(distance, spread, fee=None, slip=None):
    """Per EUR of best bid: spread on entry, adverse execution both ways, both fees.
    Hypothetical stop/target based on simulated entry, not a quoted fill."""
    fee=C['fees']['realiste'] if fee is None else finite(fee)
    slip=C['slip'] if slip is None else finite(slip)
    distance,spread=finite(distance),finite(spread)
    if not (0<distance<1 and 0<=spread<1 and 0<=fee<1 and 0<=slip<1):
        raise ValueError('cost inputs')
    entry=(1+spread)*(1+slip)
    debit=entry*(1+fee)
    credit=lambda bid: bid*(1-slip)*(1-fee)
    loss=debit-credit(entry*(1-distance))
    gain=credit(entry*(1+C['target']*distance))-debit
    return dict(roundtrip_flat_pct=100*(debit-credit(1))/debit,
                loss_pct=100*loss/debit, gain_pct=100*gain/debit,
                net_ratio=gain/loss, break_even_win_pct=100*loss/(loss+gain) if gain>0 else None,
                net_breakeven_bid_per_initial_bid=debit/((1-slip)*(1-fee)),
                note='hypothèses hors profondeur et gaps; aucun rendement garanti')


def diagnose(a,btc=None):
    p=a.get('patterns',{}); flags=p.get('flags')
    if not isinstance(flags,dict):
        flags=None
    warnings=[]
    if flags is not None:
        warnings=[k for k in cp.BEAR if flags.get(k) is True]
        if flags.get('breakout') and a.get('volume_ratio_1h_vs_20h',0)<1.5:
            warnings.append('breakout_volume_non_confirme')
    econ=None
    try:
        spread=a['spread'] if 'spread' in a else a['spread_pct']/100
        econ=economics(a['suggested_stop_pct']/100,spread)
    except (KeyError,ValueError,TypeError,ArithmeticError):
        pass
    return dict(symbol=a['symbol'],score=a.get('score',a.get('score_code')),
                candle_end=a.get('last_candle_end_utc'),market_regime=regime(btc or {}),
                asset_regime=regime(a),patterns_known=flags is not None,
                patterns=[k for k,v in flags.items() if v is True] if flags is not None else None,
                objections=warnings if flags is not None else None,economics=econ,
                mode='observation_only')


def summary(ranked,btc,attempts,positions):
    chosen={sym for sym,status in attempts if status=='entree'}
    rows=[diagnose(a,btc) for a in ranked]
    entries=[]
    for p in positions:
        if p['symbol'] not in chosen: continue
        entries.append(dict(id=p['id'],symbol=p['symbol'],actual_entry=p['entry'],actual_debit=-p['flow'],
                            planned_risk=p['risk'],stop=p['stop'],target=p['target'],
                            net_breakeven_bid=-p['flow']/(p['q']*(1-C['slip'])*(1-C['fees']['realiste']))))
    return dict(mode='observation_only',regime=regime(btc),scanned=len(rows),
                patterns_available=sum(r['patterns_known'] for r in rows),
                concerning=sum(bool(r['objections']) for r in rows),
                candidates=[r for i,r in enumerate(rows) if i<5 or r['symbol'] in chosen],
                actual_entries=entries)
