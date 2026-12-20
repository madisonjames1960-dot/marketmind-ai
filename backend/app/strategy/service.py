"""Small helpers shared by the Lab page, the Academy strategy forms and the AI tools."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.market.universe import UNIVERSE_BY_SYMBOL
from app.models import BacktestRun, StrategyRules, StrategySpec
from app.strategy import rules as R

TF_LABEL = {"1h": "1 hour", "4h": "4 hours", "1day": "daily", "file": "your file"}


def latest_rules(db: Session, spec_id) -> StrategyRules | None:
    return db.scalar(select(StrategyRules).where(StrategyRules.spec_id == spec_id).order_by(StrategyRules.version.desc()).limit(1))


def market_label(run: BacktestRun) -> str:
    name = UNIVERSE_BY_SYMBOL.get(run.symbol, {}).get("name", run.symbol)
    return f"your file ({name} costs)" if run.data_symbol.startswith("csv:") else name


def latest_lab(db: Session, spec: StrategySpec) -> dict | None:
    """The newest finished test for this form, for checks 2-5. stale = the rules or the form
    changed after that test."""
    run = db.scalar(select(BacktestRun).where(BacktestRun.spec_id == spec.id, BacktestRun.status == "done")
                    .order_by(BacktestRun.finished_at.desc()).limit(1))
    if not run:
        return None
    current = latest_rules(db, spec.id)
    stale = current is None or run.rules_id != current.id or spec.updated_at > run.created_at
    return {"run_id": str(run.id), "gates": run.gates or {}, "market": market_label(run), "timeframe": TF_LABEL.get(run.timeframe, run.timeframe),
            "date": run.finished_at.strftime("%d %b %Y"), "stale": stale, "verdict": run.verdict}


def runs_count(db: Session, spec_id) -> int:
    return db.scalar(select(func.count()).select_from(BacktestRun).where(BacktestRun.spec_id == spec_id)) or 0


def rules_out(r: StrategyRules | None, spec: StrategySpec | None = None) -> dict | None:
    if r is None:
        return None
    stale = bool(spec and spec.updated_at > r.spec_updated_at)
    return {"id": str(r.id), "version": r.version, "rules": r.rules, "plain": R.describe(r.rules) if r.rules else None,
            "untestable": r.untestable, "assumptions": r.assumptions, "suggested": r.suggested, "made_by": r.made_by,
            "note": r.note, "confirmed": r.confirmed_at is not None,
            "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None, "created_at": r.created_at.isoformat(),
            "form_changed_since": stale, "tunable": [f"{R.label_for(n)} {v:g}" for n, v in R.tunable(r.rules)] if r.rules else []}


def run_summary(run: BacktestRun) -> dict:
    res = run.results or {}
    s = res.get("summary") or {}
    return {"id": str(run.id), "spec_id": str(run.spec_id) if run.spec_id else None, "strategy_name": run.strategy_name,
            "symbol": run.symbol, "market": market_label(run), "timeframe": run.timeframe, "timeframe_label": TF_LABEL.get(run.timeframe, run.timeframe),
            "status": run.status, "step": run.step, "progress": run.progress, "error": run.error,
            "verdict": run.verdict, "verdict_text": (res.get("verdict") or {}).get("text"),
            "gates": run.gates, "trades": s.get("trades"), "return_pct": s.get("return_pct"),
            "start_money": run.settings.get("start_money"), "rules_version": run.settings.get("rules_version"),
            "created_at": run.created_at.isoformat(), "finished_at": run.finished_at.isoformat() if run.finished_at else None}
