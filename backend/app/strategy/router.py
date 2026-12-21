"""Strategy Lab API. Every query is limited to the signed-in user's own data.
Nothing here can place or allow a trade: strategy forms stay 'research only'."""
from __future__ import annotations

import time
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.academy import analyse, gemini
from app.auth.deps import client_ip, get_current_user
from app.core import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.logging import log
from app.market.universe import ASSET_CLASSES, UNIVERSE_BY_SYMBOL
from app.models import AcademySource, BacktestRun, ModelInvocation, StrategyRules, StrategySpec, User
from app.strategy import costs, data, engine, rules as R, runner, service, translate
from app.core.platform import check_limit

router = APIRouter(prefix="/lab", tags=["strategy lab"])

DEFAULT_START_MONEY = 300.0
MAX_ACTIVE_RUNS = 3
TRANSLATIONS_PER_DAY = 30


def _uid(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise HTTPException(404, "Not found.") from None


def _spec(db: Session, user: User, spec_id: str) -> StrategySpec:
    sp = db.scalar(select(StrategySpec).where(StrategySpec.id == _uid(spec_id), StrategySpec.user_id == user.id))
    if not sp:
        raise HTTPException(404, "This strategy doesn't exist or was deleted.")
    return sp


def _run(db: Session, user: User, run_id: str) -> BacktestRun:
    run = db.scalar(select(BacktestRun).where(BacktestRun.id == _uid(run_id), BacktestRun.user_id == user.id))
    if not run:
        raise HTTPException(404, "This test doesn't exist.")
    return run


def _market_out(m: dict) -> dict:
    return {"symbol": m["symbol"], "name": m["name"], "asset_class": m["asset_class"], "class_label": ASSET_CLASSES[m["asset_class"]],
            "source": "Coinbase" if m["history_source"] == "coinbase" else "Twelve Data",
            "costs": costs.default_costs(m["symbol"]), "min_size": costs.min_size(m["symbol"]),
            "timeframes": ["1h", "4h", "1day"]}


@router.get("/status")
def status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    st = user.settings
    s = get_settings()
    return {"ai_connected": gemini.configured(), "twelvedata_connected": bool(s.twelvedata_api_key),
            "markets": [_market_out(m) for m in data.testable_markets()], "timeframes": R.TIMEFRAMES,
            "defaults": {"start_money": DEFAULT_START_MONEY, "risk_pct": st.risk_per_trade_pct, "max_leverage": 1.0},
            "risk_limit_pct": st.risk_per_trade_pct, "leverage_enabled": st.leverage_enabled,
            "checks": {"min_trades": engine.MIN_TRADES, "profit_factor": engine.PROFIT_FACTOR_MIN, "oos_share_pct": int(engine.OOS_SHARE * 100),
                       "oos_min_trades": engine.OOS_MIN_TRADES, "wf_pieces": engine.WF_BLOCKS - 2, "wf_pass": engine.WF_PASS_WINDOWS,
                       "mc_runs": engine.MC_RUNS},
            "csv_files": [{"id": str(a.id), "title": a.title, "has_original": bool(a.blob_url), "rows": (a.meta.get("csv_profile") or {}).get("rows")}
                          for a in db.scalars(select(AcademySource).where(AcademySource.user_id == user.id, AcademySource.kind == "csv")
                                              .order_by(AcademySource.created_at.desc()).limit(50))]}


@router.get("/strategies")
def strategies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(StrategySpec, AcademySource).join(AcademySource, AcademySource.id == StrategySpec.source_id)
                      .where(StrategySpec.user_id == user.id).order_by(StrategySpec.updated_at.desc()).limit(300)).all()
    out = []
    for sp, src in rows:
        rl = service.latest_rules(db, sp.id)
        lab = service.latest_lab(db, sp)
        out.append({"id": str(sp.id), "name": sp.name, "source_title": src.title, "source_id": str(src.id),
                    "completeness_pct": sp.completeness_pct, "rules_complete": analyse.gates(sp.fields)[0]["status"] == "passed",
                    "rules_state": None if rl is None else ("none_testable" if rl.rules is None else ("confirmed" if rl.confirmed_at else "to_check")),
                    "runs": service.runs_count(db, sp.id), "latest": lab})
    return out


@router.get("/strategies/{spec_id}")
def strategy_detail(spec_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sp = _spec(db, user, spec_id)
    src = db.get(AcademySource, sp.source_id)
    rl = service.latest_rules(db, sp.id)
    runs = db.scalars(select(BacktestRun).where(BacktestRun.spec_id == sp.id).order_by(BacktestRun.created_at.desc()).limit(100)).all()
    versions = db.scalar(select(func.count()).select_from(StrategyRules).where(StrategyRules.spec_id == sp.id)) or 0
    return {"id": str(sp.id), "name": sp.name, "source_title": src.title if src else None, "source_id": str(sp.source_id),
            "fields": {k: sp.fields.get(k) for k in analyse.SPEC_KEYS}, "labels": dict(analyse.SPEC_FIELDS),
            "where": sp.fields.get("where"), "claimed_results": sp.fields.get("claimed_results"),
            "rules_complete": analyse.gates(sp.fields)[0]["status"] == "passed",
            "gates": analyse.gates(sp.fields, service.latest_lab(db, sp)), "status": sp.status, "can_trade": False,
            "rules": service.rules_out(rl, sp), "rules_versions": versions, "runs": [service.run_summary(r) for r in runs]}


class TranslateIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


@router.post("/strategies/{spec_id}/translate")
def translate_rules(spec_id: str, body: TranslateIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The AI suggests building blocks for the written rules. The user must confirm them."""
    sp = _spec(db, user, spec_id)
    if analyse.gates(sp.fields)[0]["status"] != "passed":
        raise HTTPException(422, "Fill in the missing core parts of this strategy in the Academy first (market, timeframe, entry, exit, stop-loss and sizing).")
    if not gemini.configured():
        raise HTTPException(503, "The AI (Gemini) isn't connected, so written rules can't be turned into building blocks yet.")
    today = datetime.combine(date.today(), datetime.min.time(), tzinfo=timezone.utc)
    used = db.scalar(select(func.count()).select_from(ModelInvocation).where(ModelInvocation.user_id == user.id,
                                                                             ModelInvocation.task == "lab_translate",
                                                                             ModelInvocation.created_at >= today)) or 0
    if used >= TRANSLATIONS_PER_DAY:
        raise HTTPException(429, f"You've used today's {TRANSLATIONS_PER_DAY} rule translations. This protects the free AI limit. Try again tomorrow.")
    note = (body.note or "").strip() or None
    t0 = time.perf_counter()
    try:
        out = translate.translate(sp.name, sp.fields, note)
    except gemini.GeminiError as e:
        db.add(ModelInvocation(user_id=user.id, provider="gemini", model="unknown", task="lab_translate", input_ref=str(sp.id),
                               latency_ms=int((time.perf_counter() - t0) * 1000), status="error", error=str(e)[:500]))
        db.commit()
        msg = ("Google's AI is busy right now. Wait a minute and try again." if e.kind in ("quota", "busy", "timeout")
               else f"The AI couldn't do this right now: {e}")
        raise HTTPException(503, msg) from None
    db.add(ModelInvocation(user_id=user.id, provider="gemini", model=out["model"] or "unknown", task="lab_translate", input_ref=str(sp.id),
                           latency_ms=int((time.perf_counter() - t0) * 1000), input_tokens=out["usage"].get("in"),
                           output_tokens=out["usage"].get("out"), status="error" if out["error"] else "ok", error=out["error"]))
    prev = service.latest_rules(db, sp.id)
    untestable = out["untestable"]
    if out["error"]:
        untestable = untestable + [{"part": "other", "text": "", "why": out["error"]}]
    rl = StrategyRules(user_id=user.id, spec_id=sp.id, version=(prev.version + 1) if prev else 1, rules=out["rules"],
                       untestable=untestable, assumptions=out["assumptions"] + ["Trade size uses your own risk setting, not the sizing in the material."],
                       suggested=out["suggested"], made_by="ai", model=out["model"], note=note, spec_updated_at=sp.updated_at)
    db.add(rl)
    audit.record(db, "lab.translate", "lab", user.id, {"strategy": str(sp.id), "version": rl.version, "testable": out["rules"] is not None},
                 client_ip(request))
    db.commit()
    return service.rules_out(rl, sp)


class RulesIn(BaseModel):
    rules: dict


@router.put("/strategies/{spec_id}/rules")
def save_rules(spec_id: str, body: RulesIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The user changes numbers or conditions. Code checks them; the user's own version counts as confirmed."""
    sp = _spec(db, user, spec_id)
    prev = service.latest_rules(db, sp.id)
    try:
        clean = R.validate(body.rules)
    except R.RuleError as e:
        raise HTTPException(422, str(e)) from None
    now = datetime.now(timezone.utc)
    rl = StrategyRules(user_id=user.id, spec_id=sp.id, version=(prev.version + 1) if prev else 1, rules=clean,
                       untestable=prev.untestable if prev else [], assumptions=prev.assumptions if prev else [],
                       suggested=prev.suggested if prev else {}, made_by="you", spec_updated_at=sp.updated_at, confirmed_at=now)
    db.add(rl)
    audit.record(db, "lab.rules_edit", "lab", user.id, {"strategy": str(sp.id), "version": rl.version}, client_ip(request))
    db.commit()
    return service.rules_out(rl, sp)


@router.post("/strategies/{spec_id}/rules/{version}/confirm")
def confirm_rules(spec_id: str, version: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sp = _spec(db, user, spec_id)
    rl = service.latest_rules(db, sp.id)
    if not rl or rl.version != version:
        raise HTTPException(409, "These aren't the newest rules. Reload the page.")
    if rl.rules is None:
        raise HTTPException(422, "There are no testable rules to confirm.")
    rl.confirmed_at = datetime.now(timezone.utc)
    rl.spec_updated_at = sp.updated_at
    audit.record(db, "lab.rules_confirm", "lab", user.id, {"strategy": str(sp.id), "version": version}, client_ip(request))
    db.commit()
    return service.rules_out(rl, sp)


class CostsIn(BaseModel):
    spread_pct: float = Field(ge=0, le=20)
    fee_pct: float = Field(ge=0, le=20)
    slippage_pct: float = Field(ge=0, le=10)
    overnight_pct: float = Field(default=0, ge=0, le=5)


class RunIn(BaseModel):
    spec_id: str
    symbol: str = Field(max_length=40)
    timeframe: str = Field(max_length=8)
    csv_source_id: str | None = None
    start_money: float = Field(default=DEFAULT_START_MONEY, ge=10, le=10_000_000)
    risk_pct: float | None = Field(default=None, gt=0, le=5)
    costs: CostsIn | None = None
    min_value: float | None = Field(default=None, ge=0, le=1_000_000)
    date_from: date | None = None
    date_to: date | None = None


@router.post("/runs", status_code=201)
def start_run(body: RunIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_limit(db, user, "lab")
    sp = _spec(db, user, body.spec_id)
    rl = service.latest_rules(db, sp.id)
    if not rl or rl.rules is None:
        raise HTTPException(422, "Turn this strategy's written rules into building blocks first.")
    if not rl.confirmed_at:
        raise HTTPException(422, "Check and confirm the rules first.")
    if sp.updated_at > rl.spec_updated_at:
        raise HTTPException(409, "The strategy form changed after these rules were made. Check the rules again and confirm them.")
    m = UNIVERSE_BY_SYMBOL.get(body.symbol)
    if not m or m not in data.testable_markets():
        raise HTTPException(422, "Pick a market from the list.")
    data_symbol, tf = body.symbol, body.timeframe
    if body.csv_source_id:
        src = db.scalar(select(AcademySource).where(AcademySource.id == _uid(body.csv_source_id), AcademySource.user_id == user.id,
                                                    AcademySource.kind == "csv"))
        if not src:
            raise HTTPException(422, "That CSV file isn't in your Academy library.")
        if not src.blob_url:
            raise HTTPException(422, "The original of that CSV file wasn't kept, so the Lab can't read all of its rows. Add it to the Academy again.")
        data_symbol, tf = f"csv:{src.id}", "file"
    elif tf not in R.TIMEFRAMES:
        raise HTTPException(422, "Pick 1 hour, 4 hours or daily.")
    elif m["history_source"] == "twelvedata" and not get_settings().twelvedata_api_key:
        raise HTTPException(503, "Forex, gold and US share prices need the Twelve Data key, which isn't set on the server.")
    limit = user.settings.risk_per_trade_pct
    risk = body.risk_pct if body.risk_pct is not None else limit
    if risk > limit + 1e-9:
        raise HTTPException(422, f"Risk per trade can't be above your limit of {limit}% (change it in Settings).")
    if body.date_from and body.date_to and body.date_from >= body.date_to:
        raise HTTPException(422, "The start date must be before the end date.")
    active = db.scalar(select(func.count()).select_from(BacktestRun).where(BacktestRun.user_id == user.id,
                                                                           BacktestRun.status.in_(("queued", "loading", "testing")))) or 0
    if active >= MAX_ACTIVE_RUNS:
        raise HTTPException(429, f"{active} tests are still running. Let them finish first.")
    normal = costs.default_costs(body.symbol)
    c = body.costs.model_dump() if body.costs else normal
    costs_ok = all(c[k] >= normal[k] - 1e-9 for k in ("spread_pct", "fee_pct", "slippage_pct"))
    ms = costs.min_size(body.symbol)
    settings = {"start_money": body.start_money, "risk_pct": risk, **c, "normal_costs": normal, "costs_ok": costs_ok,
                "min_kind": ms["kind"], "min_value": body.min_value if body.min_value is not None else ms["value"],
                "min_label": ms["label"], "max_leverage": 1.0,
                "date_from": body.date_from.isoformat() if body.date_from else None,
                "date_to": body.date_to.isoformat() if body.date_to else None,
                "rules": rl.rules, "rules_version": rl.version, "rules_made_by": rl.made_by,
                "untestable": rl.untestable, "assumptions": rl.assumptions, "currency": "USD"}
    run = BacktestRun(user_id=user.id, spec_id=sp.id, rules_id=rl.id, strategy_name=sp.name, symbol=body.symbol,
                      data_symbol=data_symbol, timeframe=tf, settings=settings, status="queued", step="Waiting to start", progress=0, meta={})
    db.add(run)
    db.flush()
    audit.record(db, "lab.run", "lab", user.id, {"run": str(run.id), "strategy": str(sp.id), "market": body.symbol, "timeframe": tf},
                 client_ip(request))
    db.commit()
    return service.run_summary(run)


@router.post("/runs/{run_id}/process")
def process(run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Does the next piece of work. The page calls this again until the test is done."""
    run = _run(db, user, run_id)
    if run.status in runner.TERMINAL:
        return {**service.run_summary(run), "wait_seconds": 0}
    if not runner.take_lease(db, run.id, user.id):
        db.refresh(run)
        return {**service.run_summary(run), "wait_seconds": 3, "busy": True}
    db.refresh(run)
    try:
        out = runner.step(db, run)
        runner.release_lease(run)
        db.commit()
    except Exception as e:  # never leave a test stuck half-way
        db.rollback()
        known = isinstance(e, (ValueError, data.CsvError)) or type(e).__name__ in ("SourceError", "SourceNotConfigured", "BlobError")
        if not known:
            log.exception("lab step failed")
        run = _run(db, user, run_id)
        run.status, run.step = "failed", "Stopped"
        run.error = (str(e) if known else f"Something went wrong while testing ({type(e).__name__}).")[:600]
        runner.release_lease(run)
        db.commit()
        out = {}
    return {**service.run_summary(run), "wait_seconds": out.get("wait_seconds", 0)}


@router.get("/runs")
def list_runs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(BacktestRun).where(BacktestRun.user_id == user.id).order_by(BacktestRun.created_at.desc()).limit(200))
    return [service.run_summary(r) for r in rows]


@router.get("/runs/{run_id}")
def run_detail(run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = _run(db, user, run_id)
    s = dict(run.settings)
    rules_plain = R.describe(s["rules"]) if s.get("rules") else None
    tries = db.scalar(select(func.count()).select_from(BacktestRun).where(BacktestRun.spec_id == run.spec_id)) if run.spec_id else None
    return {**service.run_summary(run), "settings": s, "rules_plain": rules_plain, "results": run.results,
            "tests_of_this_strategy": tries,
            "disclaimer": "Results on past prices don't promise future profit. This strategy stays research only and can't trade."}
