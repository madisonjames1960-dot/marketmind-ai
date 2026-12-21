"""Market Mind API. Every query is limited to the signed-in user's own data. Nothing here can change a risk
limit, the mode or the emergency stop, and ideas still need approval like any other idea."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import client_ip, get_current_user
from app.core import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.logging import log
from app.market.sources import SourceError
from app.market.universe import UNIVERSE_BY_SYMBOL
from app.mind import choose, evidence, health, live, regime, runner
from app.mind import library as L
from app.models import BacktestRun, ConnectedAccount, MindActivation, MindDecision, MindRun, MindStrategy, User
from app.strategy import data, rules as R
from app.trading import markets
from app.trading import service as T
from app.core.platform import check_limit

router = APIRouter(prefix="/mind", tags=["market mind"])

MAX_RUNNING = 3
MIN_GAP = timedelta(hours=20)   # a market's study can be updated at most about once a day
STARTERS = [("EURUSD", "4h"), ("GBPUSD", "4h"), ("USDJPY", "4h"), ("XAUUSD", "4h"), ("BTC-USD", "4h"), ("ETH-USD", "4h"),
            ("EURUSD", "1day"), ("GBPUSD", "1day"), ("USDJPY", "1day"), ("XAUUSD", "1day"), ("BTC-USD", "1day"), ("ETH-USD", "1day")]
TF_LABEL = {"1h": "1 hour", "4h": "4 hours", "1day": "daily"}


def _uid(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise HTTPException(404, "Not found.") from None


def _run(db: Session, user: User, run_id: str) -> MindRun:
    run = db.scalar(select(MindRun).where(MindRun.id == _uid(run_id), MindRun.user_id == user.id))
    if not run:
        raise HTTPException(404, "This study doesn't exist.")
    return run


def summary(run: MindRun) -> dict:
    res = run.results or {}
    a = res.get("adaptive") or {}
    return {"id": str(run.id), "symbol": run.symbol, "market": UNIVERSE_BY_SYMBOL.get(run.symbol, {}).get("name", run.symbol),
            "timeframe": run.timeframe, "timeframe_label": TF_LABEL.get(run.timeframe, run.timeframe), "status": run.status,
            "step": run.step, "progress": run.progress, "error": run.error, "verdict": run.verdict,
            "verdict_text": evidence.VERDICTS.get(run.verdict or ""), "live_allowed": run.live_allowed,
            "trades": a.get("trades"), "total_r": a.get("total_r"), "created_at": run.created_at.isoformat(),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None}


def _testable() -> dict[str, dict]:
    return {m["symbol"]: m for m in data.testable_markets()}


def _decision_out(d: MindDecision) -> dict:
    return {"id": d.id, "at": d.at.isoformat(), "symbol": d.symbol, "timeframe": d.timeframe, "candle": d.candle,
            "regime": d.regime, "regime_label": regime.LABELS.get(d.regime or "", d.regime), "confidence": d.confidence,
            "decision": d.decision, "summary": d.summary, "proposal_id": str(d.proposal_id) if d.proposal_id else None,
            "data": d.data}


@router.get("/status")
def status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    testable = _testable()
    latest: dict[tuple, MindRun] = {}
    for r in db.scalars(select(MindRun).where(MindRun.user_id == user.id).order_by(MindRun.created_at.desc()).limit(300)):
        latest.setdefault((r.symbol, r.timeframe), r)
    grid = []
    seen = set()
    for sym, tf in STARTERS + [k for k in latest if k not in STARTERS]:
        if (sym, tf) in seen or sym not in testable:
            continue
        seen.add((sym, tf))
        r = latest.get((sym, tf))
        ok, why = live.usable(r if r and r.status == "done" else live.latest_run(db, user.id, sym, tf), now)
        grid.append({"symbol": sym, "market": testable[sym]["name"], "timeframe": tf, "timeframe_label": TF_LABEL[tf],
                     "latest": summary(r) if r else None, "usable": ok, "why": why})
    acts = db.scalars(select(MindActivation).where(MindActivation.user_id == user.id, MindActivation.active.is_(True))
                      .order_by(MindActivation.created_at))
    accts = {a.id: a for a in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id))}
    customs = db.scalars(select(MindStrategy).where(MindStrategy.user_id == user.id, MindStrategy.active.is_(True)))
    lab_tests = db.scalars(select(BacktestRun).where(BacktestRun.user_id == user.id, BacktestRun.status == "done",
                                                     ~BacktestRun.data_symbol.startswith("csv:")).order_by(BacktestRun.created_at.desc()).limit(30))
    return {
        "twelvedata_connected": bool(get_settings().twelvedata_api_key),
        "markets": [{"symbol": m["symbol"], "name": m["name"], "asset_class": m["asset_class"], "long_only": evidence.long_only(m["symbol"])}
                    for m in testable.values()],
        "timeframes": TF_LABEL, "grid": grid,
        "types": regime.LABELS,
        "library": [{"key": t.key, "family": L.FAMILIES[t.family], "name": t.name, "version": t.version, "idea": t.idea,
                     "designed_for": [regime.LABELS[r] for r in t.designed_for], "plain": R.describe(R.validate(t.rules))} for t in L.BUILT_IN]
        + [{"key": f"custom_{s.id.hex[:10]}", "id": str(s.id), "family": L.FAMILIES["custom"], "name": s.name, "version": 1,
            "idea": "Your own strategy, added from a Strategy Lab test.", "designed_for": [], "plain": R.describe(s.rules)} for s in customs],
        "lab_tests": [{"id": str(r.id), "name": r.strategy_name, "symbol": r.symbol, "timeframe": r.timeframe, "verdict": r.verdict}
                      for r in lab_tests if (r.settings or {}).get("rules")],
        "activations": [{"id": str(a.id), "symbol": a.symbol, "market": UNIVERSE_BY_SYMBOL.get(a.symbol, {}).get("name", a.symbol),
                         "timeframe": a.timeframe, "account": accts[a.account_id].label if a.account_id in accts else "?",
                         "money": markets.money_kind(accts[a.account_id].provider, accts[a.account_id].environment) if a.account_id in accts else None,
                         "last_note": a.last_note, "last_scan_at": a.last_scan_at.isoformat() if a.last_scan_at else None} for a in acts],
        "accounts": [{"id": str(a.id), "label": a.label, "provider": a.provider, "money": markets.money_kind(a.provider, a.environment),
                      "can_trade_now": a.access_mode in ("paper", "demo_trading") or (a.access_mode == "live_trading" and a.live_unlocked_at is not None)}
                     for a in accts.values()],
        "rules": {"min_trades": choose.MIN_TRADES, "min_expectancy_r": choose.MIN_EXPECTANCY_R, "profit_factor": choose.PROFIT_FACTOR_MIN,
                  "confidence_level_pct": 95, "recent": choose.RECENT, "min_confidence_pct": int(choose.MIN_CONFIDENCE * 100),
                  "full_size_confidence_pct": int(choose.FULL_SIZE_CONFIDENCE * 100), "wf_pieces": evidence.WF_TESTED,
                  "wf_good_pieces": evidence.MIN_GOOD_PIECES, "min_test_trades": evidence.MIN_TEST_TRADES,
                  "max_age_days": live.MAX_AGE.days, "update_gap_hours": int(MIN_GAP.total_seconds() // 3600)},
        "risk_pct": user.settings.risk_per_trade_pct, "start_money": runner.START_MONEY,
    }


class NewRun(BaseModel):
    symbol: str
    timeframe: str


@router.post("/runs", status_code=201)
def new_run(body: NewRun, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_limit(db, user, "mind")
    m = _testable().get(body.symbol)
    if not m:
        raise HTTPException(422, "Market Mind can only study markets that have free past prices.")
    if body.timeframe not in TF_LABEL:
        raise HTTPException(422, "Pick 1 hour, 4 hours or daily.")
    if m["history_source"] == "twelvedata" and not get_settings().twelvedata_api_key:
        raise HTTPException(503, "Forex, gold and US share prices need the Twelve Data key, which isn't set on the server.")
    running = db.scalar(select(MindRun).where(MindRun.user_id == user.id, MindRun.symbol == body.symbol, MindRun.timeframe == body.timeframe,
                                              MindRun.status.in_(("queued", "loading", "testing"))).limit(1))
    if running:
        return summary(running)
    last = live.latest_run(db, user.id, body.symbol, body.timeframe)
    now = datetime.now(timezone.utc)
    same_method = last is not None and (last.settings or {}).get("method") == runner.METHOD_VERSION
    if last and last.finished_at and same_method and now - last.finished_at < MIN_GAP:
        raise HTTPException(409, f"This market's study was updated {int((now - last.finished_at).total_seconds() // 3600)} hours ago. "
                            "Studies can be updated about once a day, so a few new trades never retune anything.")
    active = db.scalar(select(func.count()).select_from(MindRun).where(MindRun.user_id == user.id,
                                                                       MindRun.status.in_(("queued", "loading", "testing")))) or 0
    if active >= MAX_RUNNING:
        raise HTTPException(429, f"{active} studies are still running. Let them finish first.")
    run = MindRun(user_id=user.id, symbol=body.symbol, timeframe=body.timeframe, settings=runner.new_settings(db, user, body.symbol),
                  status="queued", step="Waiting to start", progress=0, meta={}, live_allowed=False)
    db.add(run)
    db.flush()
    audit.record(db, "mind.run", "mind", user.id, {"run": str(run.id), "market": body.symbol, "timeframe": body.timeframe}, client_ip(request))
    db.commit()
    return summary(run)


@router.post("/runs/{run_id}/process")
def process(run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Does the next piece of work. The page calls this again until the study is done."""
    run = _run(db, user, run_id)
    if run.status in runner.TERMINAL:
        return {**summary(run), "wait_seconds": 0}
    if not runner.take_lease(db, run.id, user.id):
        db.refresh(run)
        return {**summary(run), "wait_seconds": 3, "busy": True}
    db.refresh(run)
    try:
        out = runner.step(db, run)
        runner.release_lease(run)
        db.commit()
    except Exception as e:  # never leave a study stuck half-way
        db.rollback()
        known = isinstance(e, ValueError) or type(e).__name__ in ("SourceError", "SourceNotConfigured")
        if not known:
            log.exception("market mind step failed")
        run = _run(db, user, run_id)
        run.status, run.step = "failed", "Stopped"
        run.error = (str(e) if known else f"Something went wrong while studying ({type(e).__name__}).")[:600]
        runner.release_lease(run)
        db.commit()
        out = {}
    return {**summary(run), "wait_seconds": out.get("wait_seconds", 0)}


@router.get("/runs")
def list_runs(symbol: str | None = None, timeframe: str | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(MindRun).where(MindRun.user_id == user.id)
    if symbol:
        q = q.where(MindRun.symbol == symbol)
    if timeframe:
        q = q.where(MindRun.timeframe == timeframe)
    return [summary(r) for r in db.scalars(q.order_by(MindRun.created_at.desc()).limit(100))]


@router.get("/runs/{run_id}")
def get_run(run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = _run(db, user, run_id)
    return {**summary(run), "settings": {k: v for k, v in run.settings.items() if k != "library"}, "results": run.results,
            "types": regime.LABELS}


@router.get("/now")
def now_reading(symbol: str, timeframe: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if symbol not in _testable() or timeframe not in TF_LABEL:
        raise HTTPException(422, "Unknown market or timeframe.")
    try:
        out = live.now_cached(db, user, symbol, timeframe)
        db.commit()
    except SourceError as e:
        raise HTTPException(503, f"Couldn't read the latest prices: {e}") from None
    return out


class AddStrategy(BaseModel):
    run_id: str


@router.post("/library", status_code=201)
def add_strategy(body: AddStrategy, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Adds a Strategy Lab test's rules to the library. It is only studied; nothing trades from it unless a study proves it."""
    run = db.scalar(select(BacktestRun).where(BacktestRun.id == _uid(body.run_id), BacktestRun.user_id == user.id))
    if not run or run.status != "done" or not (run.settings or {}).get("rules"):
        raise HTTPException(404, "That Strategy Lab test doesn't exist or has no rules.")
    try:
        rules = R.validate(run.settings["rules"])
    except R.RuleError as e:
        raise HTTPException(422, str(e)) from None
    count = db.scalar(select(func.count()).select_from(MindStrategy).where(MindStrategy.user_id == user.id, MindStrategy.active.is_(True))) or 0
    if count >= 10:
        raise HTTPException(429, "You can add up to 10 of your own strategies. Remove one first.")
    s = MindStrategy(user_id=user.id, name=run.strategy_name[:200], rules=rules, source_run_id=run.id, active=True)
    db.add(s)
    db.flush()
    audit.record(db, "mind.library_add", "mind", user.id, {"strategy": str(s.id), "lab_run": str(run.id)}, client_ip(request))
    db.commit()
    return {"id": str(s.id), "name": s.name}


@router.delete("/library/{strategy_id}")
def remove_strategy(strategy_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = db.scalar(select(MindStrategy).where(MindStrategy.id == _uid(strategy_id), MindStrategy.user_id == user.id))
    if not s:
        raise HTTPException(404, "Not found.")
    s.active = False
    audit.record(db, "mind.library_remove", "mind", user.id, {"strategy": str(s.id)}, client_ip(request))
    db.commit()
    return {"ok": True}


class NewActivation(BaseModel):
    account_id: str
    symbol: str
    timeframe: str


@router.post("/activations", status_code=201)
def activate(body: NewActivation, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        acct = T.account_of(db, user, body.account_id)
        if body.symbol not in _testable():
            raise T.TradingError("Market Mind can only watch markets it can study.")
        a = live.activate(db, user, acct, body.symbol, body.timeframe)
    except T.TradingError as e:
        db.rollback()
        raise HTTPException(e.status, e.message) from None
    audit.record(db, "mind.on", "mind", user.id, {"activation": str(a.id), "market": a.symbol, "timeframe": a.timeframe}, client_ip(request))
    db.commit()
    return {"id": str(a.id)}


@router.delete("/activations/{activation_id}")
def deactivate(activation_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.scalar(select(MindActivation).where(MindActivation.id == _uid(activation_id), MindActivation.user_id == user.id))
    if not a or not a.active:
        raise HTTPException(404, "Not found.")
    live.deactivate(db, user, a)
    audit.record(db, "mind.off", "mind", user.id, {"activation": str(a.id)}, client_ip(request))
    db.commit()
    return {"ok": True}


@router.get("/decisions")
def decisions(symbol: str | None = None, timeframe: str | None = None, limit: int = 50, before: int | None = None,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(MindDecision).where(MindDecision.user_id == user.id)
    if symbol:
        q = q.where(MindDecision.symbol == symbol)
    if timeframe:
        q = q.where(MindDecision.timeframe == timeframe)
    if before:
        q = q.where(MindDecision.id < before)
    return [_decision_out(d) for d in db.scalars(q.order_by(MindDecision.id.desc()).limit(max(1, min(limit, 200))))]


@router.get("/health")
def get_health(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return health.report(db, user.id)
