"""Public, minimal operational heartbeat; never a trade signal.

A stale heartbeat indicates loss of contact with the collector, not proof of
computer power. No identifiers, credentials, portfolio, prices or local paths
are sent. GitHub issue is separate from main and cannot trigger the engine.
"""
import datetime as dt
import json
import math
import os
import shutil
import subprocess
import time

SCHEMA="collector-presence-v1"
REPO="enerclicgroup-cyber/crypto-market-relay-public"
ISSUE=17
INTERVAL=300
STALE=720
CLOCK_TOLERANCE=120
UTC=dt.timezone.utc


def timestamp(v):
    t=dt.datetime.fromisoformat(v.replace("Z","+00:00"))
    if t.tzinfo is None: raise ValueError("timezone required")
    return t.timestamp()


def iso(t):
    return dt.datetime.fromtimestamp(t,UTC).isoformat()


def packet(status, at, report=None):
    if status not in ("running","stopped"): raise ValueError("status")
    r=report or {}
    breadth=r.get("breadth",{})
    traders=r.get("traders",{})
    # Counts only; deliberately no account addresses or prices in the issue.
    result=dict(schema=SCHEMA,status=status,observed_at_utc=iso(at),
                execution_eligible=False)
    if status=="running":
        result["market_counts"]={k:max(0,int(breadth.get(k,0) or 0)) for k in
                                 ("venue_pairs","unique_pairs","eur_pairs","dated_snapshots")}
        result["focused_attempted"]=len(r.get("markets",{}))
        result["focused_with_data"]=sum("signal" in m for m in r.get("markets",{}).values())
        coverage=r.get("focus_coverage",{})
        result["focus_coverage"]={k:max(0,int(coverage.get(k,0) or 0)) for k in
            ("window_minutes","completed_cycles","distinct_attempted","distinct_with_data","pool_target","per_cycle_cap")}
        result["watchlist"]=max(0,int(traders.get("watchlist_size",0) or 0))
        result["traders_checked"]=max(0,int(traders.get("successful",0) or 0))
    return result


def body(p):
    return "Statut technique du collecteur de recherche (aucune donnée personnelle, aucune décision de marché). Le cloud reste indépendant.\n\n```json\n"+json.dumps(p,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n```"


def classify(issue, now):
    """Callers must use the live GitHub issue, not cached text. Fail closed."""
    try:
        if issue.get("state")!="open": raise ValueError("issue closed")
        text=issue["body"]
        p=json.loads(text.split("```json\n",1)[1].split("\n```",1)[0])
        if p["schema"]!=SCHEMA or p.get("execution_eligible") is not False:
            raise ValueError("schema")
        if p["status"]=="awaiting_first_heartbeat" and p.get("observed_at_utc") is None:
            return dict(mode="cloud_only",reason="awaiting_first_heartbeat")
        if p["status"] not in ("running","stopped"): raise ValueError("status")
        at=timestamp(p["observed_at_utc"])
        updated=timestamp(issue["updated_at"])
        age=now-at
        if not math.isfinite(age) or age<0 or abs(updated-at)>CLOCK_TOLERANCE or updated>now+CLOCK_TOLERANCE:
            raise ValueError("clock or server timestamp")
        reason="explicit_stop" if p["status"]=="stopped" else "stale_heartbeat" if age>STALE else "fresh_heartbeat"
        return dict(mode="local_plus_cloud" if reason=="fresh_heartbeat" else "cloud_only",
                    reason=reason,age_seconds=age,observed_at_utc=p["observed_at_utc"])
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError):
        return dict(mode="cloud_only",reason="presence_unverified")


def send(p):
    if not shutil.which("gh"): raise RuntimeError("gh unavailable")
    result=subprocess.run(["gh","api","--method","PATCH",f"repos/{REPO}/issues/{ISSUE}","--input","-"],
        input=json.dumps({"body":body(p)},ensure_ascii=False),text=True,capture_output=True,timeout=10,
        env={**os.environ,"GH_PROMPT_DISABLED":"1"})
    if result.returncode: raise RuntimeError("presence update unavailable")
    response=json.loads(result.stdout)
    if response.get("body")!=body(p): raise RuntimeError("presence update not confirmed")


class Publisher:
    def __init__(self,enabled=True):
        self.enabled=enabled
        self.last_attempt=None

    def update(self,report):
        if not self.enabled: return "disabled"
        now=time.monotonic()
        if self.last_attempt is not None and now-self.last_attempt<INTERVAL:
            return "waiting"
        self.last_attempt=now
        try:
            send(packet("running",time.time(),report))
            return "confirmed"
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
            return "unconfirmed_cloud_only_if_stale"

    def stop(self):
        # Best effort for an orderly stop; unclean exits are handled by expiry.
        if self.enabled and self.last_attempt is not None:
            try: send(packet("stopped",time.time()))
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired): pass
