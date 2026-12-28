"""Objective, causal OHLCV hypotheses. Not trading rules or forecasts.

Only completed, aligned candles may be passed; hourly by default. Fixed definitions intentionally
avoid discretionary chart drawing and do not infer trader intent.
"""
import math
from statistics import median

VERSION = "three-candles-v1"
HOUR = 3600
BULL = ("three_bullish", "morning_star", "bullish_engulfing", "bullish_fvg",
        "breakout", "breakout_retest", "sweep_reclaim", "double_bottom")
BEAR = ("three_bearish", "evening_star", "bearish_engulfing", "bearish_fvg",
        "breakdown", "failed_breakout", "double_top")


def describe(candles, step=HOUR):
    """Use exact same closed bars as scanner, never add points to its score."""
    if step not in (60,HOUR): raise ValueError("unsupported candle timeframe")
    ts, o, h, l, c, v = (candles[k] for k in ("t", "o", "h", "l", "c", "v"))
    if not (len(ts) == len(o) == len(h) == len(l) == len(c) == len(v) >= 25):
        raise ValueError("insufficient candles")
    rows = list(zip(ts, o, h, l, c, v))[-25:]
    if any(not all(map(math.isfinite, r)) or not
           (0 < r[3] <= min(r[1], r[4]) <= max(r[1], r[4]) <= r[2] and r[5] >= 0)
           for r in rows):
        raise ValueError("invalid candles")
    if any(b[0]-a[0] != step for a,b in zip(rows, rows[1:])):
        raise ValueError("gaps")
    if rows[-1][0]+step != candles["last_end"]:
        raise ValueError("invalid close time")
    a,b,d = rows[-3:]
    prior = rows[:-3]
    scale = median(r[2]-r[3] for r in prior)
    if scale <= 0:
        raise ValueError("flat reference")
    def body(r): return abs(r[4]-r[1])
    def bullish(r): return r[4]>r[1] and body(r)>=0.5*scale and body(r)>=0.5*(r[2]-r[3])
    def bearish(r): return r[4]<r[1] and body(r)>=0.5*scale and body(r)>=0.5*(r[2]-r[3])
    up = prior[-1][4] > prior[-5][4]
    down = prior[-1][4] < prior[-5][4]
    average_volume = sum(r[5] for r in rows[-21:-1])/20
    vr = d[5]/average_volume if average_volume > 0 else None
    resistance = max(r[2] for r in rows[-21:-1])
    support = min(r[3] for r in rows[-21:-1])
    old_resistance = max(r[2] for r in rows[-22:-2])
    # Simple double extremum with at least two intervening closed bars.
    history = rows[-25:-1]
    lows = [i for i in range(1,len(history)-1)
            if history[i][3]<history[i-1][3] and history[i][3]<history[i+1][3]]
    highs = [i for i in range(1,len(history)-1)
             if history[i][2]>history[i-1][2] and history[i][2]>history[i+1][2]]
    def double(pivots, idx, top):
        if len(pivots)<2: return False
        i,j=pivots[-2:]
        if j-i<3 or abs(history[i][idx]-history[j][idx])>0.5*scale:
            return False
        neck=(min(r[3] for r in history[i+1:j]) if top else max(r[2] for r in history[i+1:j]))
        return b[4]>=neck>d[4] if top else b[4]<=neck<d[4]
    flags = {
        "three_bullish":all(bullish(r) for r in (a,b,d)) and a[4]<b[4]<d[4]
            and b[1]>=a[1] and d[1]>=b[1],
        "three_bearish":all(bearish(r) for r in (a,b,d)) and a[4]>b[4]>d[4]
            and b[1]<=a[1] and d[1]<=b[1],
        "morning_star":down and bearish(a) and body(b)<=0.5*body(a)
            and bullish(d) and d[4]>(a[1]+a[4])/2,
        "evening_star":up and bullish(a) and body(b)<=0.5*body(a)
            and bearish(d) and d[4]<(a[1]+a[4])/2,
        "bullish_engulfing":b[4]<b[1] and bullish(d) and d[1]<=b[4] and d[4]>=b[1],
        "bearish_engulfing":b[4]>b[1] and bearish(d) and d[1]>=b[4] and d[4]<=b[1],
        "bullish_fvg":a[2]<d[3] and bullish(b),
        "bearish_fvg":a[3]>d[2] and bearish(b),
        "breakout":d[4]>resistance, "breakdown":d[4]<support,
        "breakout_retest":b[4]>old_resistance and d[3]<=old_resistance<d[4],
        "sweep_reclaim":d[3]<support<d[4],
        "failed_breakout":d[2]>resistance>=d[4],
        "double_bottom":double(lows,3,False), "double_top":double(highs,2,True),
        "doji":body(d)<=0.1*(d[2]-d[3]) and d[2]>d[3],
    }
    return dict(version=VERSION, candle_end_utc=candles["last_end"],
                flags=flags, volume_ratio=vr,
                confirmed_three_bullish=flags["three_bullish"] and vr is not None
                    and vr>=1.5 and not flags["failed_breakout"],
                mode="observation_only")
