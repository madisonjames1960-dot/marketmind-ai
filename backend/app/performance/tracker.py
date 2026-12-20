"""Phase 8: is MarketMind as good as it says?

1. Accuracy: every weekly top pick, AI trade idea and strategy signal is a direction call. After its time is up
   (7 days for weekly picks, 3 days for ideas) we compare the price and record whether the call was right.
   Calibration: ideas stated at 70% confidence should be right about 70% of the time.
2. Strategy health: a switched-on strategy's real (paper/demo/live) results are compared with its Lab test.
   A clearly weakening strategy is switched off automatically and the user is told.
Plain code, no AI. Prices come from the same market-data service as research."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (BacktestRun, Notification, PredictionRecord, StrategyActivation, StrategySpec, TradePosition,
                        WeeklyReport)
from app.trading import journal, prices
from app.trading.service import utcnow

WEEKLY_DAYS = 7
BUCKETS = [(0, 49), (50, 59), (60, 69), (70, 79), (80, 100)]
MIN_FOR_VERDICT = 10
MIN_TRADES_HEALTH = 10


def record_weekly_picks(db: Session) -> int:
    """Shared across users: the weekly report is the same for everyone."""
    r = db.scalar(select(WeeklyReport).where(WeeklyReport.kind.in_(("weekly", "refresh", "manual")))
                  .order_by(WeeklyReport.generated_at.desc()).limit(1))
    if not r:
        return 0
    n = 0
    for t in (r.payload or {}).get("top_opportunities") or []:
        if t.get("bias") not in ("long", "short"):
            continue
        ref = f"week-{r.week_start}"
        if db.scalar(select(PredictionRecord.id).where(PredictionRecord.source == "weekly_pick", PredictionRecord.source_ref == ref,
                                                       PredictionRecord.symbol == t["symbol"])):
            continue
        p = prices.price_now(db, t["symbol"])
        if not p:
            continue
        db.add(PredictionRecord(user_id=None, source="weekly_pick", source_ref=ref, symbol=t["symbol"], bias=t["bias"],
                                confidence=int(round(t.get("score") or 0)), start_price=p, made_at=utcnow(),
                                due_at=utcnow() + timedelta(days=WEEKLY_DAYS)))
        n += 1
    db.flush()
    return n


def resolve_due(db: Session, limit: int = 60) -> int:
    n = 0
    for rec in db.scalars(select(PredictionRecord).where(PredictionRecord.resolved_at.is_(None), PredictionRecord.due_at <= utcnow())
                          .order_by(PredictionRecord.due_at).limit(limit)).all():
        p = prices.price_now(db, rec.symbol)
        if not p:
            continue
        move = (p - rec.start_price) / rec.start_price * 100
        rec.end_price, rec.move_pct, rec.resolved_at = p, round(move, 3), utcnow()
        rec.correct = move > 0 if rec.bias == "long" else move < 0
        n += 1
    db.flush()
    return n


def accuracy(db: Session, user_id) -> dict:
    db.flush()
    rows = db.scalars(select(PredictionRecord).where(or_(PredictionRecord.user_id == user_id, PredictionRecord.user_id.is_(None)),
                                                     PredictionRecord.resolved_at.is_not(None))).all()
    pending = db.scalar(select(PredictionRecord.id).where(or_(PredictionRecord.user_id == user_id, PredictionRecord.user_id.is_(None)),
                                                          PredictionRecord.resolved_at.is_(None)).limit(1)) is not None
    by_source = {}
    for src, label in (("weekly_pick", "Weekly top picks (after 7 days)"), ("ai_idea", "AI trade ideas (after 3 days)"),
                       ("strategy_signal", "Strategy signals (after 3 days)")):
        rs = [r for r in rows if r.source == src]
        hits = sum(1 for r in rs if r.correct)
        by_source[src] = {"label": label, "count": len(rs), "correct": hits,
                          "hit_rate_pct": round(hits / len(rs) * 100, 1) if rs else None,
                          "avg_move_in_called_direction_pct": round(sum((r.move_pct if r.bias == "long" else -r.move_pct) for r in rs) / len(rs), 2) if rs else None}
    calib = []
    for lo, hi in BUCKETS:
        rs = [r for r in rows if r.source != "weekly_pick" and r.confidence is not None and lo <= r.confidence <= hi]
        if not rs:
            continue
        stated = sum(r.confidence for r in rs) / len(rs)
        actual = sum(1 for r in rs if r.correct) / len(rs) * 100
        verdict = "too few to judge" if len(rs) < MIN_FOR_VERDICT else (
            "over-confident" if actual < stated - 10 else "under-confident" if actual > stated + 10 else "about right")
        calib.append({"bucket": f"{lo}–{hi}%", "count": len(rs), "stated_pct": round(stated, 1), "actual_pct": round(actual, 1), "verdict": verdict})
    recent = sorted(rows, key=lambda r: r.resolved_at, reverse=True)[:25]
    return {"by_source": by_source, "calibration": calib, "has_pending": pending,
            "recent": [{"source": r.source, "symbol": r.symbol, "bias": r.bias, "confidence": r.confidence, "move_pct": r.move_pct,
                        "correct": r.correct, "made_at": r.made_at.isoformat(), "resolved_at": r.resolved_at.isoformat()} for r in recent],
            "note": "A call counts as right when the price moved in the called direction by the end of its window. "
                    "This measures direction only — not profit after costs."}


def _r_multiple(p: TradePosition) -> float | None:
    if p.pnl is None or not p.risk_amount:
        return None
    return p.pnl / p.risk_amount  # risk_amount and pnl are both in dollars for paper/crypto; MT5 USD accounts match too


def strategy_health(db: Session, user_id, auto_switch_off: bool = True) -> list[dict]:
    db.flush()
    out = []
    specs = db.scalars(select(StrategySpec).where(StrategySpec.user_id == user_id)).all()
    for spec in specs:
        closed = db.scalars(select(TradePosition).where(TradePosition.strategy_spec_id == spec.id, TradePosition.status == "closed",
                                                        TradePosition.close_reason != "paper reset")).all()
        acts = db.scalars(select(StrategyActivation).where(StrategyActivation.spec_id == spec.id)).all()
        if not closed and not acts:
            continue
        run = db.scalar(select(BacktestRun).where(BacktestRun.spec_id == spec.id, BacktestRun.status == "done")
                        .order_by(BacktestRun.finished_at.desc()).limit(1))
        test = ((run.results or {}).get("summary") or {}) if run else {}
        rs = [r for r in (_r_multiple(p) for p in closed) if r is not None]
        n = len(rs)
        live = {"trades": n, "win_rate_pct": round(sum(1 for r in rs if r > 0) / n * 100, 1) if n else None,
                "expectancy_r": round(sum(rs) / n, 3) if n else None, "total_pnl": round(sum(p.pnl or 0 for p in closed), 2)}
        status, why = "not_enough_trades", f"{n} finished trade(s); judged after {MIN_TRADES_HEALTH}."
        if n >= MIN_TRADES_HEALTH and test.get("expectancy_r") is not None:
            t_exp, t_win = test["expectancy_r"], test.get("win_rate_pct") or 0
            if live["expectancy_r"] < 0 or live["expectancy_r"] < t_exp * 0.25:
                status, why = "weakening", f"Earning {live['expectancy_r']:+.2f}R per trade vs {t_exp:+.2f}R in the Lab."
            elif live["expectancy_r"] < t_exp * 0.6 or (live["win_rate_pct"] or 0) < t_win - 15:
                status, why = "watch", f"Below the Lab: {live['expectancy_r']:+.2f}R vs {t_exp:+.2f}R per trade, win rate {live['win_rate_pct']}% vs {t_win}%."
            else:
                status, why = "healthy", f"In line with the Lab: {live['expectancy_r']:+.2f}R vs {t_exp:+.2f}R per trade."
        switched_off = False
        if status == "weakening" and auto_switch_off:
            for a in acts:
                if a.enabled:
                    a.enabled = False
                    switched_off = True
            if switched_off:
                journal.write(db, user_id, "strategy_off", f"Strategy '{spec.name}' switched off automatically: {why}")
                db.add(Notification(user_id=user_id, kind="strategy_weakening", title=f"Strategy switched off: {spec.name}",
                                    body=why + " Test it again in the Strategy Lab before switching it back on.", link="/app/performance"))
        out.append({"strategy_id": str(spec.id), "name": spec.name, "status": status, "why": why, "real": live,
                    "lab": {k: test.get(k) for k in ("trades", "win_rate_pct", "expectancy_r", "max_drawdown_pct")} if test else None,
                    "active_on": sum(1 for a in acts if a.enabled), "switched_off_now": switched_off})
    return out
