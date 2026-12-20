"""Market Mind's health checks: is the evidence still fresh, has the market's behaviour changed, are strategies
losing their edge, and do live (paper/demo/real) results match what the study expected?

Nothing here changes a choice by itself. A change only reaches live trading through a NEW study that passes the
walk-forward test, and studies can be refreshed at most once a day, so a few trades can never retune anything."""
from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.market.universe import UNIVERSE_BY_SYMBOL
from app.mind import choose, regime
from app.mind.live import MAX_AGE
from app.models import MindActivation, MindRun, TradePosition, TradeProposal

FRESH_DAYS = 14
DRIFT_WARN = 0.25      # population stability index: above this the mix of market types has clearly changed
LIVE_MIN_TRADES = 10


def psi(expected: dict, actual: dict) -> float:
    """How different two mixes of market types are (0 = same; above 0.25 = clearly changed)."""
    keys = set(expected) | set(actual)
    total = 0.0
    for k in keys:
        e = max(expected.get(k, 0.0) / 100, 0.005)
        a = max(actual.get(k, 0.0) / 100, 0.005)
        total += (a - e) * math.log(a / e)
    return round(total, 3)


def _picks(run: MindRun) -> dict[str, str]:
    return {r: c["pick"] for r, c in ((run.results or {}).get("model") or {}).items() if c.get("pick")}


def _name(run: MindRun, key: str | None) -> str | None:
    if not key:
        return None
    for s in (run.results or {}).get("library", []):
        for c in s["configs"]:
            if c["key"] == key:
                return f"{s['name']} ({c['label']})"
    return key


def market_health(db: Session, user_id, symbol: str, tf: str, now: datetime | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    runs = list(db.scalars(select(MindRun).where(MindRun.user_id == user_id, MindRun.symbol == symbol, MindRun.timeframe == tf,
                                                 MindRun.status == "done").order_by(MindRun.finished_at.desc()).limit(2)))
    if not runs:
        return None
    run, prev = runs[0], (runs[1] if len(runs) > 1 else None)
    res = run.results or {}
    age = (now - run.finished_at).total_seconds() / 86400 if run.finished_at else 999
    flags: list[dict] = []
    if age > MAX_AGE.days:
        flags.append({"level": "bad", "text": f"The study is {age:.0f} days old, so Market Mind won't trade from it. Update it."})
    elif age > FRESH_DAYS:
        flags.append({"level": "warn", "text": f"The study is {age:.0f} days old. Updating it soon keeps the evidence current."})
    drift = psi(res.get("regime_share") or {}, res.get("regime_recent") or {})
    if drift > DRIFT_WARN:
        flags.append({"level": "warn", "text": "The market has behaved differently lately: the mix of market types in the last 100 "
                      "candles is clearly unlike the history the study learned from."})
    changes = []
    if prev:
        a, b = _picks(prev), _picks(run)
        for reg in regime.TYPES:
            if a.get(reg) and not b.get(reg):
                changes.append({"regime": reg, "kind": "lost", "text": f"{_name(prev, a[reg])} lost its edge when the market is "
                                f"\"{regime.LABELS[reg].lower()}\" (it qualified in the previous study, not in this one)."})
            elif b.get(reg) and not a.get(reg):
                changes.append({"regime": reg, "kind": "new", "text": f"{_name(run, b[reg])} newly qualifies when the market is "
                                f"\"{regime.LABELS[reg].lower()}\"."})
            elif a.get(reg) and b.get(reg) and a[reg] != b[reg]:
                changes.append({"regime": reg, "kind": "switched", "text": f"When the market is \"{regime.LABELS[reg].lower()}\", the "
                                f"choice changed from {_name(prev, a[reg])} to {_name(run, b[reg])}."})
        if prev.verdict == "proven" and run.verdict != "proven":
            flags.append({"level": "bad", "text": "The previous study was proven but the newest is not, so Market Mind stopped suggesting trades here."})
    # what happened live, against what the study expected
    acts = [a.id for a in db.scalars(select(MindActivation).where(MindActivation.user_id == user_id, MindActivation.symbol == symbol,
                                                                  MindActivation.timeframe == tf))]
    live = {"trades": 0}
    if acts:
        rows = db.execute(select(TradePosition.pnl, TradePosition.risk_amount, TradePosition.money).join(
            TradeProposal, TradeProposal.id == TradePosition.proposal_id).where(
            TradeProposal.mind_activation_id.in_(acts), TradePosition.status == "closed")).all()
        rs = [p / r for p, r, _m in rows if p is not None and r]
        live = choose.stats(rs) if rs else {"trades": 0}
        exp = (res.get("adaptive") or {}).get("mean_r")
        live["expected_mean_r"] = exp
        if live.get("trades", 0) >= LIVE_MIN_TRADES and exp is not None and live["mean_r"] < min(0.0, exp) - 0.5:
            flags.append({"level": "bad", "text": f"Live trades from Market Mind here are doing much worse than the study expected "
                          f"({live['mean_r']:+.2f}R vs {exp:+.2f}R per trade). Consider switching it off and updating the study."})
    status = "bad" if any(f["level"] == "bad" for f in flags) else "warn" if flags else "ok"
    return {"symbol": symbol, "market": UNIVERSE_BY_SYMBOL.get(symbol, {}).get("name", symbol), "timeframe": tf,
            "run_id": str(run.id), "verdict": run.verdict, "live_allowed": run.live_allowed, "age_days": round(age, 1),
            "drift_psi": drift, "regime_share": res.get("regime_share"), "regime_recent": res.get("regime_recent"),
            "changes": changes, "flags": flags, "status": status, "live": live,
            "picks": {reg: _name(run, k) for reg, k in _picks(run).items()}}


def report(db: Session, user_id, now: datetime | None = None) -> dict:
    """Every market studied, plus which strategies hold up across markets and which only work in certain conditions."""
    pairs = db.execute(select(MindRun.symbol, MindRun.timeframe).where(MindRun.user_id == user_id, MindRun.status == "done")
                       .distinct()).all()
    markets = [h for h in (market_health(db, user_id, s, t, now) for s, t in pairs) if h]
    families: dict[str, dict] = {}
    for h in markets:
        run = db.get(MindRun, h["run_id"])
        for reg, key in _picks(run).items():
            strat = key.split("#")[0]
            name = next((s["name"] for s in run.results.get("library", []) if s["key"] == strat), strat)
            f = families.setdefault(strat, {"key": strat, "name": name, "places": set(), "regimes": set()})
            f["places"].add(f"{h['market']} {h['timeframe']}")
            f["regimes"].add(regime.LABELS[reg])
    strategies = []
    for f in families.values():
        kind = "consistent" if len(f["places"]) >= 2 else "conditional"
        strategies.append({"key": f["key"], "name": f["name"], "kind": kind, "places": sorted(f["places"]), "regimes": sorted(f["regimes"]),
                           "text": ("Qualifies in several markets: " if kind == "consistent" else "Only works under specific conditions: ")
                           + ", ".join(sorted(f["places"])) + " — when the market is " + ", ".join(m.lower() for m in sorted(f["regimes"])) + "."})
    strategies.sort(key=lambda s: (s["kind"] != "consistent", -len(s["places"])))
    return {"markets": sorted(markets, key=lambda m: (m["status"] != "bad", m["status"] != "warn", m["market"])), "strategies": strategies}
