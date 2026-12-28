"""Chronological, read-only comparison. Never sends orders or changes ledger."""
import argparse
import time
from datetime import datetime
from pathlib import Path
import backtest
import engine
import scan
from common import C, UTC, read

ASSETS=("BTC","ETH","SOL","XRP","ADA","DOGE","LINK","AVAX")
VARIANTS=("reference","three_bullish","morning_star","no_bear_or_failed_breakout")


def compare(pool, asof):
    frames=backtest.prepare(pool,asof)
    if len(frames)<100: raise ValueError("insufficient matched hours")
    variants={k:[] for k in VARIANTS}
    for t,signals,bars in frames:
        valid=[a for a in signals if "flags" in a.get("patterns",{})]
        variants["reference"].append((t,valid,bars))
        for key in VARIANTS[1:]:
            def selected(a):
                p=a["patterns"]; f=p["flags"]
                if key=="three_bullish": return p["confirmed_three_bullish"]
                if key=="morning_star": return f["morning_star"]
                return not any(f[k] for k in ("three_bearish","evening_star","failed_breakout","bearish_engulfing"))
            variants[key].append((t,[a for a in valid if selected(a)],bars))
    n=len(frames); a,b=n*3//5,n*4//5
    results={}
    print(f"Matched hours: {n} | Predeclared pairs: {', '.join(ASSETS)} | observed pool: {', '.join(p['symbol'] for p in pool)}")
    print("| Window | Variant | Closed trades | Net EUR (all marks) | Drawdown % |")
    print("|---|---|---:|---:|---:|")
    for label,l,r in [("train",0,a),("validation",a,b),("test",b,n)]:
        results[label]={}
        for key in VARIANTS:
            m=backtest.simulate(variants[key][l:r],engine.REAL,C["validation"])
            results[label][key]=m
            print(f'|{label}|{key}|{m["trades"]}|{m["net"]:.2f}|{m["drawdown_pct"]}|')
    print("Diagnostic only. Existing risk/fee assumptions, hourly bars and conservative stop order; current spread/volume proxies, survivor bias, no historical depth; no activation.")
    return results


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache")
    parser.add_argument("--asof")
    args=parser.parse_args()
    asof=datetime.fromisoformat(args.asof).timestamp() if args.asof else datetime.now(UTC).timestamp()
    pool,_=scan.build_universe(*[scan.fetch_result(scan.KRAKEN+k) for k in ("AssetPairs","Ticker")],minimum=C["minVolume"])
    pool=[p for p in pool if p["symbol"] in ASSETS]
    for p in pool:
        try:
            if args.cache:
                raw=read(Path(args.cache)/(p["symbol"]+".json"));p["rows"]=raw["rows"]
            else:
                time.sleep(.5)
                raw=scan.fetch_result(scan.KRAKEN+"OHLC?pair="+p["key"]+"&interval=60")
                p["rows"]=next(v for k,v in raw.items() if k!="last")
        except (OSError,ValueError,KeyError,StopIteration) as exc:
            print("Unavailable",p["symbol"],type(exc).__name__)
    compare([p for p in pool if p.get("rows")],asof)

if __name__=="__main__":
    main()
