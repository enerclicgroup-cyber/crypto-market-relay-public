"""Read-only ledger audit + retrospective hypotheses. No portfolio writes."""
import argparse
import csv
import json
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

import candle_patterns
import engine
import scan
from common import C, UTC, read, stamp

P = engine.day


def load_ledger(root):
    s = read(root / "state/portfolio.json")
    engine.audit(s)
    journal = [json.loads(line) for line in (root / "data/journal.jsonl").read_text().splitlines() if line]
    operations = [x for j in journal for x in j.get("operations", [])]
    if operations != s["transactions"] or journal[-1]["id"] != s["decision_id"]:
        raise ValueError("journal/portfolio mismatch")
    with (root / "data/equity.csv").open() as f:
        curve = [(stamp(x["date"]), float(x["capital"])) for x in csv.DictReader(f)]
    if not curve or abs(curve[-1][1]-s["capital_actuel_eur"]) > 1e-7:
        raise ValueError("equity/portfolio mismatch")
    if any(b[0]<=a[0] for a,b in zip(curve, curve[1:])):
        raise ValueError("duplicate or unordered marks")
    return s, journal, curve


def metrics(trades):
    return dict(n=len(trades), wins=sum(p["net"]>0 for p in trades),
                net=sum(p["net"] for p in trades))


def audit(root, market=None):
    s,journal,curve = load_ledger(root)
    tx = {x["id"]:x for x in s["transactions"]}
    closed = s["positions_fermees"]
    all_positions = closed+s["positions_ouvertes"]
    marks = defaultdict(list)
    for j in journal:
        for p in j.get("positions", []):
            if "id" in p and "bid" in p:
                t=stamp(p.get("observed",j["date"]))
                if t>=stamp(p["date"]):
                    marks[p["id"]].append((t,p["q"]*p["bid"]*(1-C["slip"])*(1-C["fees"]["realiste"])+p["flow"]))
    daily = defaultdict(list)
    for t,nav in curve: daily[P(t)].append((t,nav))
    per_day = []
    start = s["capital_initial_eur"]
    for day,rows in sorted(daily.items()):
        hi,lo = max(rows,key=lambda x:x[1]),min(rows,key=lambda x:x[1])
        ended = [p for p in closed if P(stamp(p["exit"]))==day]
        end = rows[-1][1]
        per_day.append(dict(day=str(day), start=start, end=end, delta=end-start,
            pct=100*(end/start-1), target=start*1.01, target_observed=hi[1]>=start*1.01,
            high=hi[1], high_at=hi[0].isoformat(), low=lo[1],low_at=lo[0].isoformat(),
            last_at=rows[-1][0].isoformat(), first_at=rows[0][0].isoformat(),
            marks=len(rows), realized=sum(p["net"] for p in ended)))
        start=end
    details=[]
    groups=defaultdict(list)
    features_by_name=defaultdict(list)
    for p in all_positions:
        buy=tx[p["id"]]; sell=tx.get(p.get("sell"))
        observed=marks[p["id"]]
        if sell: observed=[*observed,(stamp(sell["date"]),p["net"])]
        f=None; failure=None
        if market is not None:
            try:
                raw=market[p["symbol"]]
                if raw["key"]!=p["key"] or p["platform"]!="kraken_public":
                    raise ValueError("different venue/pair")
                at=stamp(p["date"]).timestamp()
                rows=[r for r in raw["rows"] if float(r[0])+3600<=at]
                bars=scan.parse_candles(rows,at)
                if bars["last_end"]!=int(at//3600)*3600:
                    raise ValueError("stale bars")
                f=candle_patterns.describe(bars)
                indicators=scan.analyse(p["symbol"],bars,0,None)
                f["trend_up"]=indicators["points"]["tendance"]==2
                f["momentum_positive"]=indicators["change_4h_pct"]>0
                f["rsi14"]=indicators["rsi14"]
                f["volume_ratio"]=indicators["volume_ratio_1h_vs_20h"]
                f["entry_vs_last_close_pct"]=100*(p["entry"]/bars["c"][-1]-1)
            except (ValueError,TypeError,KeyError,IndexError,ArithmeticError) as exc:
                failure=str(exc)
        prior=[q for q in closed if q["id"]!=p["id"] and q["symbol"]==p["symbol"]
               and stamp(q["exit"])<=stamp(p["date"])]
        delay=min(((stamp(p["date"])-stamp(q["exit"])).total_seconds() for q in prior),default=None)
        positive=sorted(t for t,v in observed if v>0)
        peak=max((v for _,v in observed),default=None)
        realization=p.get("net")
        r=dict(id=p["id"],symbol=p["symbol"],entry_at=p["date"],exit_at=p.get("exit"),
          score=p["score"], reason=p.get("reason","open"), risk=p["risk"],
          entry_eur=-buy["flow"], fees=buy["fee"]+(sell["fee"] if sell else 0),
          net=p.get("net",p["q"]*p["bid"]+p["flow"]),
          peak=peak, first_positive_at=positive[0].isoformat() if positive else None,
          giveback_eur=peak-realization if peak is not None and realization is not None else None,
          positive_then_loss=bool(positive and realization is not None and realization<0),
          realized_r=realization/p["risk"] if realization is not None and p["risk"]>0 else None,
          gross_before_fees=realization+buy["fee"]+sell["fee"] if sell else None,
          hold_hours=(stamp(p["exit"])-stamp(p["date"])).total_seconds()/3600 if sell else None,
          trough=min((v for _,v in observed),default=None), marks=len(observed),
          reentry_seconds=delay, patterns=f, patterns_error=failure)
        details.append(r)
        if sell:
            groups[p["score"]].append(p)
            if f:
                features_by_name["covered"].append(p)
                for k,v in f["flags"].items():
                    if v: features_by_name[k].append(p)
                if f["confirmed_three_bullish"]: features_by_name["confirmed_three_bullish"].append(p)
                for k in ("trend_up","momentum_positive"):
                    if f[k]: features_by_name[k].append(p)
    return dict(version=s["version"],date=s["date"],capital=s["capital_actuel_eur"],
        cash=s["cash_eur"], realized=s["pnl_realise_eur"],latent=s["pnl_latent_eur"],
        fees=s["frais_cumules_eur"], ledger="checked", transactions=len(tx),
        daily=per_day,trades=details,scores={str(k):metrics(v) for k,v in sorted(groups.items())},
        patterns={k:metrics(v) for k,v in sorted(features_by_name.items())},
        exits={reason:metrics([p for p in closed if p["reason"]==reason]) for reason in sorted({p["reason"] for p in closed})},
        profit_then_loss=sum(r['positive_then_loss'] for r in details),
        losses_beyond_planned=sum(r['realized_r'] is not None and r['realized_r']<-1 for r in details),
        historical_source="Kraken OHLC 60m retrieved retrospectively; only closed before each original entry",
        limits="sampled conditional net liquidation estimates using current fee/slip configuration; actual exit from ledger; marks not continuous; last pre-day mark proxy; association not causation; no historic spread/depth reconstruction; fees included in net")


def get_market(s, cache=None):
    out={}
    for p in s["positions_fermees"]+s["positions_ouvertes"]:
        sym=p["symbol"]
        if sym in out or p["platform"]!="kraken_public": continue
        try:
            if cache:
                out[sym]=read(Path(cache)/(sym+".json"))
            else:
                time.sleep(0.35)
                raw=scan.fetch_result(scan.KRAKEN+"OHLC?pair="+p["key"]+"&interval=60",timeout=10)
                out[sym]=dict(key=p["key"], rows=next(v for k,v in raw.items() if k!="last"),
                              retrieved=datetime.now(UTC).isoformat())
        except (OSError,ValueError,KeyError,StopIteration) as exc:
            print(sym, "history unavailable",type(exc).__name__)
    return out


def print_report(r):
    print(f'# Audit {r["version"]} — {r["date"]}')
    print(f'Capital {r["capital"]:.2f} € | cash {r["cash"]:.2f} € | réalisé {r["realized"]:+.2f} € | latent {r["latent"]:+.2f} € | frais {r["fees"]:.2f} € (déjà inclus)')
    print(f'Contrôle registre : {r["transactions"]} opérations concordantes.')
    print('\n| Jour Paris | Capital fin | Δ net | % | Plus bas | Plus haut | cible +1% atteinte lors d’un relevé |')
    print('|---|---:|---:|---:|---:|---:|---|')
    for d in r["daily"]:
        print(f'|{d["day"]}|{d["end"]:.2f}|{d["delta"]:+.2f}|{d["pct"]:+.2f}%|{d["low"]:.2f}|{d["high"]:.2f}|{d["target_observed"]}|')
    print('\n| Actif | Entrée UTC | Sortie UTC | Net € | Pic observé € | Creux observé € | Risque prévu € | Figures avant entrée |')
    print('|---|---|---|---:|---:|---:|---:|---|')
    for p in r["trades"]:
        f=p["patterns"]; flags=", ".join(k for k,v in f["flags"].items() if v) if f else "indisponible"
        peak="n/d" if p["peak"] is None else f'{p["peak"]:+.2f}'
        trough="n/d" if p["trough"] is None else f'{p["trough"]:+.2f}'
        print(f'|{p["symbol"]}|{p["entry_at"][:16]}|{str(p["exit_at"])[:16]}|{p["net"]:+.2f}|{peak}|{trough}|{p["risk"]:.2f}|{flags or "aucune"}|')
    print('\nSorties:',json.dumps(r["exits"],ensure_ascii=False))
    print('Positions observées positives après frais puis perdantes:',r['profit_then_loss'])
    print('Pertes dépassant le risque prévu:',r['losses_beyond_planned'])
    print('\nScores:',json.dumps(r["scores"],ensure_ascii=False))
    print('\nFigures (groupes qui se recouvrent, aucune causalité):',json.dumps(r["patterns"],ensure_ascii=False))
    print('\nLimites:',r["limits"])


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--cache",help="Optional independently downloaded OHLC files")
    parser.add_argument("--ledger-only",action="store_true")
    args=parser.parse_args()
    s,_,_=load_ledger(args.root)
    market=None if args.ledger_only else get_market(s,args.cache)
    report=audit(args.root,market)
    print_report(report)

if __name__=="__main__":
    main()
