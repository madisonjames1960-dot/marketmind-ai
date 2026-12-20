"""Trading, Risk Centre and Journal API. Every query is limited to the signed-in user's own data.
Approvals only come from these endpoints (the website, with the web-client header). The AI chat has no
approve, send or close tool."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import client_ip, get_current_user
from app.core import audit
from app.core.db import get_db
from app.models import (ConnectedAccount, JournalEntry, StrategyActivation, StrategySpec, TradeOrder, TradePosition,
                        TradeProposal, User)
from app.risk import engine, markets
from app.trading import readiness, service as T, signals
from app.trading.service import TradingError

router = APIRouter(tags=["trading"])


def _fail(e: TradingError):
    raise HTTPException(e.status, e.message)


def _uuid(v: str) -> uuid.UUID:
    try:
        return uuid.UUID(v)
    except ValueError:
        raise HTTPException(404, "Not found.") from None


def proposal_view(p: TradeProposal, label: str | None = None, problem: str | None = None) -> dict:
    return {"problem": problem, "id": str(p.id), "account_id": str(p.account_id), "account": label, "symbol": p.symbol, "side": p.side,
            "entry_price": p.entry_price, "stop_loss": p.stop_loss, "take_profit": p.take_profit, "risk_pct": p.risk_pct,
            "risk_amount": p.risk_amount, "quantity": p.quantity, "source": p.source, "reason": p.reason, "confidence": p.confidence,
            "status": p.status, "risk_check": p.risk_check, "created_at": p.created_at.isoformat(), "expires_at": p.expires_at.isoformat(),
            "decided_by": p.decided_by,
            "reward_risk": round(abs(p.take_profit - p.entry_price) / abs(p.entry_price - p.stop_loss), 2) if p.entry_price != p.stop_loss else None}


def position_view(db: Session, p: TradePosition, label: str, env: str) -> dict:
    return {"id": str(p.id), "account": label, "account_id": str(p.account_id), "environment": env, "symbol": p.symbol,
            "broker_symbol": p.broker_symbol, "side": p.side, "quantity": p.quantity, "entry_price": p.entry_price,
            "stop_loss": p.stop_loss, "take_profit": p.take_profit, "stop_verified": p.stop_verified, "status": p.status,
            "currency": p.currency, "opened_at": p.opened_at.isoformat(), "open_pl": round(T.open_pl(db, p), 2) if p.status != "closed" else None,
            "closed_at": p.closed_at.isoformat() if p.closed_at else None, "exit_price": p.exit_price, "pnl": p.pnl,
            "close_reason": p.close_reason}


@router.get("/trading/overview")
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    T.monitor(db, user.id)
    st = T.settings_of(db, user.id)
    accts = db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id).order_by(ConnectedAccount.created_at)).all()
    labels = {a.id: a.label for a in accts}
    envs = {a.id: a.environment for a in accts}
    props = db.scalars(select(TradeProposal).where(TradeProposal.user_id == user.id).order_by(TradeProposal.created_at.desc()).limit(40)).all()
    positions = db.scalars(select(TradePosition).where(TradePosition.user_id == user.id).order_by(TradePosition.opened_at.desc()).limit(60)).all()
    orders = db.scalars(select(TradeOrder).where(TradeOrder.account_id.in_(list(labels) or [uuid.uuid4()]))
                        .order_by(TradeOrder.created_at.desc()).limit(20)).all()
    lo = T.losses(db, user.id, st)
    errors = {o.proposal_id: o.error for o in db.scalars(select(TradeOrder).where(
        TradeOrder.proposal_id.in_([p.id for p in props] or [uuid.uuid4()]), TradeOrder.error.is_not(None)))}
    db.commit()
    return {
        "mode": st.operating_mode, "paused": st.trading_paused, "paused_reason": st.paused_reason,
        "watchdog_age_s": round((T.utcnow() - st.watchdog_seen_at).total_seconds()) if st.watchdog_seen_at else None,
        "watchdog_ok": bool(st.watchdog_seen_at and (T.utcnow() - st.watchdog_seen_at).total_seconds() <= engine.MAX_WATCHDOG_AGE_S),
        "losses": lo,
        "accounts": [{"id": str(a.id), "label": a.label, "provider": a.provider, "environment": a.environment, "access_mode": a.access_mode,
                      "status": a.status, "can_trade": a.access_mode in T.TRADING_MODES} for a in accts],
        "proposals": [proposal_view(p, labels.get(p.account_id), errors.get(p.id)) for p in props],
        "open_positions": [position_view(db, p, labels.get(p.account_id), envs.get(p.account_id)) for p in positions if p.status != "closed"],
        "closed_positions": [position_view(db, p, labels.get(p.account_id), envs.get(p.account_id)) for p in positions if p.status == "closed"][:30],
        "orders": [{"id": str(o.id), "account": labels.get(o.account_id), "action": o.action, "status": o.status, "error": o.error,
                    "created_at": o.created_at.isoformat()} for o in orders],
    }


@router.get("/trading/markets")
def tradeable(account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.market.universe import UNIVERSE
    a = db.scalar(select(ConnectedAccount).where(ConnectedAccount.id == _uuid(account_id), ConnectedAccount.user_id == user.id))
    if not a:
        raise HTTPException(404, "Not found.")
    return {"markets": [{"symbol": m["symbol"], "name": m["name"]} for m in UNIVERSE if markets.allowed(m["symbol"], a.provider, a.environment)[0]]}


@router.get("/trading/price")
def price(symbol: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.trading import prices
    p = prices.price_now(db, symbol.upper()[:20])
    db.commit()
    return {"symbol": symbol.upper(), "price": p}


class NewIdea(BaseModel):
    account_id: str
    symbol: str = Field(max_length=20)
    side: Literal["buy", "sell"]
    stop_loss: float = Field(gt=0)
    take_profit: float = Field(gt=0)
    risk_pct: float | None = Field(None, gt=0, le=5)
    reason: str = Field("", max_length=1000)


@router.post("/trading/proposals")
def new_idea(body: NewIdea, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        p = T.propose(db, user, _uuid(body.account_id), body.symbol, body.side, body.stop_loss, body.take_profit, body.risk_pct,
                      "user", body.reason)
    except TradingError as e:
        db.rollback()
        _fail(e)
    audit.record(db, "trade_idea", "trading", user.id, {"proposal_id": str(p.id), "status": p.status}, client_ip(request))
    db.commit()
    return proposal_view(p)


@router.post("/trading/proposals/{pid}/approve")
def approve(pid: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        p = T.approve(db, user, pid)
    except TradingError as e:
        db.rollback()
        _fail(e)
    audit.record(db, "trade_approved", "trading", user.id, {"proposal_id": pid, "result": p.status}, client_ip(request))
    db.commit()
    return proposal_view(p)


@router.post("/trading/proposals/{pid}/reject")
def reject(pid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        p = T.reject(db, user, pid)
    except TradingError as e:
        _fail(e)
    db.commit()
    return proposal_view(p)


@router.post("/trading/positions/{pid}/close")
def close(pid: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        p = T.close_position(db, user, pid)
    except TradingError as e:
        db.rollback()
        _fail(e)
    audit.record(db, "position_close", "trading", user.id, {"position_id": pid, "status": p.status}, client_ip(request))
    db.commit()
    return {"status": p.status, "pnl": p.pnl}


class Stop(BaseModel):
    reason: str = Field("Emergency stop pressed", max_length=200)
    close_all: bool = False


@router.post("/trading/emergency-stop")
def stop(body: Stop, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = T.emergency_stop(db, user, body.reason or "Emergency stop pressed", body.close_all)
    audit.record(db, "emergency_stop", "trading", user.id, {"close_all": body.close_all, **r}, client_ip(request))
    db.commit()
    return r


@router.post("/trading/resume")
def resume(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    T.resume(db, user)
    audit.record(db, "trading_resumed", "trading", user.id, {}, client_ip(request))
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ Risk Centre

@router.get("/risk/status")
def risk_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    T.monitor(db, user.id)
    st = T.settings_of(db, user.id)
    lo = T.losses(db, user.id, st)
    accts = db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id).order_by(ConnectedAccount.created_at)).all()
    eq = sum((T.account_for_engine(db, a).equity_usd or 0) for a in accts if a.access_mode in T.TRADING_MODES)
    tests = engine.self_test()
    out = {
        "limits": {"risk_per_trade_pct": st.risk_per_trade_pct, "daily_loss_limit_pct": st.daily_loss_limit_pct,
                   "weekly_loss_limit_pct": st.weekly_loss_limit_pct, "max_positions": st.max_positions,
                   "leverage_enabled": st.leverage_enabled, "live_max_risk_usd": st.live_max_risk_usd,
                   "live_daily_loss_usd": st.live_daily_loss_usd},
        "trading_equity_usd": round(eq, 2), "losses": lo,
        "daily_cap_usd": round(eq * st.daily_loss_limit_pct / 100, 2), "weekly_cap_usd": round(eq * st.weekly_loss_limit_pct / 100, 2),
        "mode": st.operating_mode, "paused": st.trading_paused, "paused_reason": st.paused_reason,
        "paused_at": st.paused_at.isoformat() if st.paused_at else None,
        "watchdog_seen_at": st.watchdog_seen_at.isoformat() if st.watchdog_seen_at else None,
        "watchdog_ok": bool(st.watchdog_seen_at and (T.utcnow() - st.watchdog_seen_at).total_seconds() <= engine.MAX_WATCHDOG_AGE_S),
        "self_test": tests, "self_test_ok": all(t["passed"] for t in tests),
        "practice_trades": readiness.practice_trades(db, user.id), "practice_needed": readiness.MIN_PRACTICE_TRADES,
        "accounts": [],
    }
    for a in accts:
        item = {"id": str(a.id), "label": a.label, "provider": a.provider, "environment": a.environment, "access_mode": a.access_mode,
                "status": a.status, "key_can_trade": T.key_can_trade(a)}
        if a.environment == "live" and a.provider != "paper":
            item["live_checklist"] = readiness.live_checklist(db, user, a)
        out["accounts"].append(item)
    db.commit()
    return out


class Caps(BaseModel):
    live_max_risk_usd: float | None = Field(None, gt=0, le=10)
    live_daily_loss_usd: float | None = Field(None, gt=0, le=25)


@router.patch("/risk/caps")
def caps(body: Caps, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    st = T.settings_of(db, user.id)
    changes = {}
    for k in ("live_max_risk_usd", "live_daily_loss_usd"):
        v = getattr(body, k)
        if v is not None:
            changes[k] = [getattr(st, k), v]
            setattr(st, k, v)
    audit.record(db, "live_caps_changed", "trading", user.id, changes, client_ip(request))
    db.commit()
    return {"ok": True}


class ModeIn(BaseModel):
    mode: Literal["read_only", "demo_trading", "live_trading"]
    password: str | None = Field(None, max_length=200)
    phrase: str | None = Field(None, max_length=60)


@router.post("/risk/accounts/{aid}/mode")
def account_mode(aid: str, body: ModeIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.scalar(select(ConnectedAccount).where(ConnectedAccount.id == _uuid(aid), ConnectedAccount.user_id == user.id))
    if not a:
        raise HTTPException(404, "Not found.")
    try:
        readiness.set_mode(db, user, a, body.mode, body.password, body.phrase)
    except TradingError as e:
        db.rollback()
        audit.record(db, "account_mode_refused", "trading", user.id, {"account_id": aid, "mode": body.mode, "reason": e.message[:200]}, client_ip(request))
        db.commit()
        _fail(e)
    audit.record(db, "account_mode_changed", "trading", user.id, {"account_id": aid, "mode": body.mode}, client_ip(request))
    db.commit()
    return {"access_mode": a.access_mode}


# ------------------------------------------------------------------ strategies switched on

@router.get("/trading/strategies")
def strategies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.strategy.service import latest_lab
    acts = db.scalars(select(StrategyActivation).where(StrategyActivation.user_id == user.id)).all()
    specs = db.scalars(select(StrategySpec).where(StrategySpec.user_id == user.id)).all()
    names = {s.id: s.name for s in specs}
    labels = {a.id: a.label for a in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id))}
    tested = []
    for s in specs:
        lab = latest_lab(db, s)
        if lab:
            tested.append({"id": str(s.id), "name": s.name, "verdict": lab["verdict"], "stale": lab["stale"], "market": lab["market"],
                           "timeframe": lab["timeframe"]})
    return {"active": [{"id": str(a.id), "strategy": names.get(a.spec_id), "account": labels.get(a.account_id), "symbol": a.symbol,
                        "timeframe": a.timeframe, "risk_pct": a.risk_pct, "enabled": a.enabled,
                        "last_checked_at": a.last_checked_at.isoformat() if a.last_checked_at else None,
                        "last_signal_time": a.last_signal_time} for a in acts],
            "tested": tested}


class Activate(BaseModel):
    spec_id: str
    account_id: str
    risk_pct: float | None = Field(None, gt=0, le=5)


@router.post("/trading/strategies")
def activate(body: Activate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        act = signals.activate(db, user, _uuid(body.spec_id), _uuid(body.account_id), body.risk_pct)
    except TradingError as e:
        db.rollback()
        _fail(e)
    audit.record(db, "strategy_activated", "trading", user.id, {"spec_id": body.spec_id, "account_id": body.account_id}, client_ip(request))
    db.commit()
    return {"id": str(act.id)}


class Toggle(BaseModel):
    enabled: bool


@router.patch("/trading/strategies/{aid}")
def toggle(aid: str, body: Toggle, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    act = db.scalar(select(StrategyActivation).where(StrategyActivation.id == _uuid(aid), StrategyActivation.user_id == user.id))
    if not act:
        raise HTTPException(404, "Not found.")
    act.enabled = body.enabled
    from app.trading import journal
    journal.write(db, user.id, "strategy_on" if body.enabled else "strategy_off",
                  f"Strategy for {act.symbol} switched {'on' if body.enabled else 'off'} by you.", act.account_id)
    db.commit()
    return {"enabled": act.enabled}


@router.post("/trading/strategies/scan")
def scan(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = signals.scan(db, user, force=True)
    db.commit()
    return {"results": r}


# ------------------------------------------------------------------ journal

@router.get("/journal")
def journal_list(kind: str | None = None, account_id: str | None = None, limit: int = 100, before: int | None = None,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(JournalEntry).where(JournalEntry.user_id == user.id)
    if kind:
        q = q.where(JournalEntry.kind == kind[:30])
    if account_id:
        q = q.where(JournalEntry.account_id == _uuid(account_id))
    if before:
        q = q.where(JournalEntry.id < before)
    rows = db.scalars(q.order_by(JournalEntry.id.desc()).limit(max(1, min(limit, 200)))).all()
    labels = {a.id: a.label for a in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id))}
    return {"entries": [{"id": e.id, "kind": e.kind, "message": e.message, "account": labels.get(e.account_id) if e.account_id else None,
                         "proposal_id": str(e.proposal_id) if e.proposal_id else None, "data": e.data,
                         "created_at": e.created_at.isoformat()} for e in rows]}
