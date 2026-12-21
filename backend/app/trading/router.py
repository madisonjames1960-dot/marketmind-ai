"""Trading API. Every change here needs the signed-in user's own session cookie and the web client's
security header, so only the user's taps in the app can approve trades. The AI chat has no access to
these endpoints; its only trading tool creates ideas."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import client_ip, get_current_user
from app.brokers import portfolio
from app.brokers import service as brokers
from app.core import audit
from app.core.db import get_db
from app.core.security import verify_password
from app.market.universe import UNIVERSE, UNIVERSE_BY_SYMBOL
from app.models import (BacktestRun, ConnectedAccount, StrategyActivation, TradeJournal, TradePosition, TradeProposal, User)
from app.trading import journal, markets, signals, tick
from app.trading import service as T

router = APIRouter(tags=["trading"])


def _fail(e: T.TradingError):
    raise HTTPException(e.status, e.message)


def _uuid(v: str) -> uuid.UUID:
    try:
        return uuid.UUID(v)
    except ValueError:
        raise HTTPException(404, "Not found.") from None


def _proposal(db: Session, user: User, pid: str) -> TradeProposal:
    p = db.scalar(select(TradeProposal).where(TradeProposal.id == _uuid(pid), TradeProposal.user_id == user.id))
    if not p:
        raise HTTPException(404, "Not found.")
    return p


def _position(db: Session, user: User, pid: str) -> TradePosition:
    p = db.scalar(select(TradePosition).where(TradePosition.id == _uuid(pid), TradePosition.user_id == user.id))
    if not p:
        raise HTTPException(404, "Not found.")
    return p


def _account(db: Session, user: User, aid: str) -> ConnectedAccount:
    try:
        return T.account_of(db, user, aid)
    except T.TradingError as e:
        _fail(e)


class Idea(BaseModel):
    account_id: str
    symbol: str = Field(max_length=20)
    side: Literal["buy", "sell"]
    stop_loss: float = Field(gt=0)
    take_profit: float = Field(gt=0)
    risk_pct: float | None = Field(None, gt=0, le=5)
    reason: str = Field("", max_length=1000)
    place: bool = False  # True: this tap is also the approval


class Emergency(BaseModel):
    on: bool
    close_all: bool = False


class Switch(BaseModel):
    on: bool


class Unlock(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    confirm_text: str = Field(max_length=100)


class Caps(BaseModel):
    live_max_risk_usd: float = Field(gt=0, le=10)
    live_daily_loss_usd: float = Field(gt=0, le=25)
    password: str | None = Field(None, max_length=200)


class Protections(BaseModel):
    max_drawdown_pct: float = Field(ge=1, le=50)
    max_losing_streak: int = Field(ge=1, le=20)
    losing_streak_pause_hours: int = Field(ge=1, le=168)
    max_open_risk_pct: float = Field(gt=0, le=20)
    password: str | None = Field(None, max_length=200)


class Activate(BaseModel):
    run_id: str
    account_id: str


def _accounts_view(db: Session, user: User, now: datetime) -> list[dict]:
    out = []
    for a in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id).order_by(ConnectedAccount.created_at)):
        st = T.account_state(db, a, now)
        out.append({"id": str(a.id), "label": a.label, "provider": a.provider, "provider_name": brokers.PROVIDER_NAMES[a.provider],
                    "environment": a.environment, "money": markets.money_kind(a.provider, a.environment), "access_mode": a.access_mode,
                    "status": a.status, "live_unlocked": a.live_unlocked_at is not None, "equity": st["equity"],
                    "spendable": st["spendable"], "currency": st["currency"], "fresh": st["fresh"],
                    "can_trade_now": a.access_mode in ("paper", "demo_trading") or (a.access_mode == "live_trading" and a.live_unlocked_at is not None),
                    "key_allows_trading": bool((a.permissions or {}).get("trade")) or a.provider == "paper",
                    "open_trades": len(T.open_positions(db, a.id))})
    return out


def _limits(db: Session, user: User, now: datetime) -> dict:
    st = T.settings_of(db, user)
    day, week = T.period_starts(st, now)
    return {"risk_per_trade_pct": st.risk_per_trade_pct, "daily_loss_limit_pct": st.daily_loss_limit_pct,
            "weekly_loss_limit_pct": st.weekly_loss_limit_pct, "max_positions": st.max_positions, "leverage": st.leverage_enabled,
            "live_max_risk_usd": st.live_max_risk_usd, "live_daily_loss_usd": st.live_daily_loss_usd,
            "max_drawdown_pct": st.max_drawdown_pct, "max_losing_streak": st.max_losing_streak,
            "losing_streak_pause_hours": st.losing_streak_pause_hours, "max_open_risk_pct": st.max_open_risk_pct,
            "real_today_usd": round(T.real_day_pl_usd(db, user.id, day), 2), "day_starts": day.isoformat(), "week_starts": week.isoformat()}


@router.get("/trading/overview")
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    st = T.settings_of(db, user)
    accts = {a.id: a for a in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id))}
    waiting = db.scalars(select(TradeProposal).where(TradeProposal.user_id == user.id, TradeProposal.status == "waiting",
                                                     TradeProposal.expires_at > now).order_by(TradeProposal.created_at.desc()))
    recent = db.scalars(select(TradeProposal).where(TradeProposal.user_id == user.id, TradeProposal.status != "waiting")
                        .order_by(TradeProposal.created_at.desc()).limit(10))
    open_ = db.scalars(select(TradePosition).where(TradePosition.user_id == user.id, TradePosition.status.in_(("opening", "open", "closing")))
                       .order_by(TradePosition.created_at.desc()))
    closed = db.scalars(select(TradePosition).where(TradePosition.user_id == user.id, TradePosition.status.in_(("closed", "failed")))
                        .order_by(TradePosition.created_at.desc()).limit(20))
    finished = {m: db.scalar(select(func.count()).select_from(TradePosition).where(
        TradePosition.user_id == user.id, TradePosition.money == m, TradePosition.status == "closed")) or 0 for m in ("paper", "demo", "real")}
    return {
        "mode": st.operating_mode, "emergency_stop": st.emergency_stop, "emergency_reason": st.emergency_reason,
        "emergency_at": st.emergency_at.isoformat() if st.emergency_at else None,
        "watcher": T.watcher_status(db, user.id, now), "limits": _limits(db, user, now),
        "accounts": _accounts_view(db, user, now),
        "waiting": [T.proposal_view(p, accts.get(p.account_id)) for p in waiting],
        "recent_ideas": [T.proposal_view(p, accts.get(p.account_id)) for p in recent],
        "open": [T.position_view(db, p, accts.get(p.account_id)) for p in open_],
        "closed": [T.position_view(db, p, accts.get(p.account_id)) for p in closed],
        "finished_trades": finished,
        "markets": [{"symbol": m["symbol"], "name": m["name"], "class": m["asset_class"]} for m in UNIVERSE
                    if m.get("data_source") and m["asset_class"] != "derivative"],
        "live_confirm_text": T.LIVE_CONFIRM_TEXT,
    }


@router.post("/trading/check")
def dry_run(body: Idea, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Runs the safety checks without saving anything."""
    if body.symbol not in UNIVERSE_BY_SYMBOL:
        raise HTTPException(422, "Unknown market.")
    acct = _account(db, user, body.account_id)
    try:
        result, _ = T.evaluate(db, user, acct, body.symbol, body.side, body.stop_loss, body.take_profit, body.risk_pct)
    except T.TradingError as e:
        _fail(e)
    db.rollback()  # nothing is saved by a check (a sync or price may have been cached already)
    return result


@router.post("/trading/proposals")
def new_idea(body: Idea, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.symbol not in UNIVERSE_BY_SYMBOL:
        raise HTTPException(422, "Unknown market.")
    try:
        p = T.create_proposal(db, user, account_id=body.account_id, symbol=body.symbol, side=body.side, stop_loss=body.stop_loss,
                              take_profit=body.take_profit, risk_pct=body.risk_pct, source="you", reason=body.reason)
        audit.record(db, "trading.idea", "trading", user.id, {"proposal": str(p.id), "status": p.status}, client_ip(request))
        db.commit()
        pos = None
        if body.place and p.status == "waiting":
            try:
                pos = T.approve(db, user, p, by="you")
                audit.record(db, "trading.approved", "trading", user.id, {"proposal": str(p.id), "position": str(pos.id)}, client_ip(request))
                db.commit()
            except T.TradingError as e:
                db.commit()  # keep the journal lines and the new check result
                acct = db.get(ConnectedAccount, p.account_id)
                return {"proposal": T.proposal_view(p, acct), "position": None, "message": e.message}
    except T.TradingError as e:
        db.rollback()
        _fail(e)
    acct = db.get(ConnectedAccount, p.account_id)
    return {"proposal": T.proposal_view(p, acct), "position": T.position_view(db, pos, acct) if pos else None}


@router.get("/trading/proposals/{pid}")
def get_idea(pid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """One idea, for the Approve / Reject card under a chat answer."""
    p = _proposal(db, user, pid)
    if p.status == "waiting" and p.expires_at <= T.utcnow():
        T.reject(db, user, p, by="expired")
        db.commit()
    acct = db.get(ConnectedAccount, p.account_id)
    out = T.proposal_view(p, acct)
    if p.signal_id:
        from app.models import Signal
        s = db.get(Signal, p.signal_id)
        out["signal"] = {"strategy": s.strategy_name, "proof": s.proof, "regime": s.regime} if s else None
    return {"proposal": out}


@router.post("/trading/proposals/{pid}/approve")
def approve(pid: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = _proposal(db, user, pid)
    try:
        pos = T.approve(db, user, p, by="you")
    except T.TradingError as e:
        db.commit()
        _fail(e)
    audit.record(db, "trading.approved", "trading", user.id, {"proposal": str(p.id), "position": str(pos.id)}, client_ip(request))
    db.commit()
    acct = db.get(ConnectedAccount, p.account_id)
    return {"proposal": T.proposal_view(p, acct), "position": T.position_view(db, pos, acct)}


@router.post("/trading/proposals/{pid}/reject")
def reject(pid: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = _proposal(db, user, pid)
    try:
        T.reject(db, user, p, by="you")
    except T.TradingError as e:
        _fail(e)
    audit.record(db, "trading.rejected", "trading", user.id, {"proposal": str(p.id)}, client_ip(request))
    db.commit()
    return {"proposal": T.proposal_view(p, db.get(ConnectedAccount, p.account_id))}


@router.post("/trading/positions/{pid}/close")
def close(pid: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    pos = _position(db, user, pid)
    try:
        T.close_position(db, user, pos, "you")
    except T.TradingError as e:
        db.commit()
        _fail(e)
    audit.record(db, "trading.close", "trading", user.id, {"position": str(pos.id)}, client_ip(request))
    db.commit()
    return {"position": T.position_view(db, pos, db.get(ConnectedAccount, pos.account_id))}


@router.post("/trading/emergency")
def emergency(body: Emergency, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = T.set_emergency(db, user, body.on, body.close_all)
    audit.record(db, "trading.emergency_" + ("on" if body.on else "off"), "trading", user.id, {"close_all": body.close_all}, client_ip(request))
    db.commit()
    return r


@router.post("/trading/accounts/{aid}/trading")
def account_trading(aid: str, body: Switch, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _account(db, user, aid)
    try:
        T.set_account_trading(db, user, acct, body.on)
    except T.TradingError as e:
        _fail(e)
    audit.record(db, "trading.account_" + ("on" if body.on else "off"), "trading", user.id, {"account": str(acct.id)}, client_ip(request))
    db.commit()
    return {"access_mode": acct.access_mode}


@router.get("/trading/accounts/{aid}/live-checklist")
def checklist(aid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _account(db, user, aid)
    items = T.live_checklist(db, user, acct)
    return {"items": items, "ready": all(i["ok"] for i in items), "confirm_text": T.LIVE_CONFIRM_TEXT,
            "unlocked": acct.live_unlocked_at is not None}


@router.post("/trading/accounts/{aid}/unlock")
def unlock(aid: str, body: Unlock, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _account(db, user, aid)
    try:
        T.unlock_live(db, user, acct, body.password, body.confirm_text)
    except T.TradingError as e:
        audit.record(db, "trading.live_unlock_refused", "trading", user.id, {"account": str(acct.id), "why": e.message[:200]}, client_ip(request))
        db.commit()
        _fail(e)
    audit.record(db, "trading.live_unlocked", "trading", user.id, {"account": str(acct.id)}, client_ip(request))
    db.commit()
    return {"access_mode": acct.access_mode, "unlocked": True}


@router.patch("/trading/caps")
def caps(body: Caps, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    st = T.settings_of(db, user)
    raising = body.live_max_risk_usd > st.live_max_risk_usd or body.live_daily_loss_usd > st.live_daily_loss_usd
    if raising and not verify_password(body.password or "", user.password_hash):
        raise HTTPException(403, "Raising a real-money cap needs your password.")
    before = (st.live_max_risk_usd, st.live_daily_loss_usd)
    st.live_max_risk_usd, st.live_daily_loss_usd = body.live_max_risk_usd, body.live_daily_loss_usd
    journal.write(db, user.id, "note", f"Real-money caps changed from ${before[0]:g} a trade / ${before[1]:g} a day to "
                  f"${body.live_max_risk_usd:g} / ${body.live_daily_loss_usd:g}.")
    audit.record(db, "trading.caps", "trading", user.id, {"before": before, "after": [body.live_max_risk_usd, body.live_daily_loss_usd]},
                 client_ip(request))
    db.commit()
    return {"live_max_risk_usd": st.live_max_risk_usd, "live_daily_loss_usd": st.live_daily_loss_usd}


@router.patch("/trading/protections")
def protections(body: Protections, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Drawdown stop, losing-streak pause and the limit for all open trades together. Tightening is free;
    loosening any of them needs the password, like the real-money caps."""
    st = T.settings_of(db, user)
    loosening = (body.max_drawdown_pct > st.max_drawdown_pct or body.max_losing_streak > st.max_losing_streak
                 or body.losing_streak_pause_hours < st.losing_streak_pause_hours or body.max_open_risk_pct > st.max_open_risk_pct)
    if loosening and not verify_password(body.password or "", user.password_hash):
        raise HTTPException(403, "Loosening a safety limit needs your password.")
    before = [st.max_drawdown_pct, st.max_losing_streak, st.losing_streak_pause_hours, st.max_open_risk_pct]
    st.max_drawdown_pct, st.max_losing_streak = body.max_drawdown_pct, body.max_losing_streak
    st.losing_streak_pause_hours, st.max_open_risk_pct = body.losing_streak_pause_hours, body.max_open_risk_pct
    after = [st.max_drawdown_pct, st.max_losing_streak, st.losing_streak_pause_hours, st.max_open_risk_pct]
    journal.write(db, user.id, "note", f"Safety limits changed: drawdown stop {before[0]:g}% → {after[0]:g}%, pause after "
                  f"{before[1]} → {after[1]} losses in a row for {before[2]} → {after[2]} hours, all open trades together "
                  f"{before[3]:g}% → {after[3]:g}%.")
    audit.record(db, "trading.protections", "trading", user.id, {"before": before, "after": after, "loosened": loosening},
                 client_ip(request))
    db.commit()
    return {"max_drawdown_pct": st.max_drawdown_pct, "max_losing_streak": st.max_losing_streak,
            "losing_streak_pause_hours": st.losing_streak_pause_hours, "max_open_risk_pct": st.max_open_risk_pct}


@router.get("/trading/journal")
def get_journal(limit: int = 100, before: int | None = None, kind: str | None = None, money: str | None = None,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(TradeJournal).where(TradeJournal.user_id == user.id)
    if before:
        q = q.where(TradeJournal.id < before)
    if kind:
        q = q.where(TradeJournal.kind == kind[:30])
    if money in ("paper", "demo", "real"):
        q = q.where(TradeJournal.money == money)
    rows = db.scalars(q.order_by(TradeJournal.id.desc()).limit(max(1, min(limit, 300)))).all()
    labels = {a.id: a.label for a in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id))}
    out = []
    for r in rows:
        v = journal.view(r)
        v["account"] = labels.get(r.account_id)
        out.append(v)
    return {"entries": out, "more": len(rows) == max(1, min(limit, 300)), "kinds": journal.KINDS}


@router.get("/trading/strategies")
def strategies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    passed = db.scalars(select(BacktestRun).where(BacktestRun.user_id == user.id, BacktestRun.verdict == "passed")
                        .order_by(BacktestRun.created_at.desc()).limit(50)).all()
    acts = db.scalars(select(StrategyActivation).where(StrategyActivation.user_id == user.id)
                      .order_by(StrategyActivation.created_at.desc()).limit(50)).all()
    labels = {a.id: a.label for a in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id))}
    return {
        "passed_tests": [{"id": str(r.id), "strategy": r.strategy_name, "symbol": r.symbol,
                          "market": UNIVERSE_BY_SYMBOL.get(r.symbol, {}).get("name", r.symbol), "timeframe": r.timeframe,
                          "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                          "can_switch_on": signals.can_activate(r)[0], "why_not": signals.can_activate(r)[1]} for r in passed],
        "switched_on": [{"id": str(a.id), "run_id": str(a.run_id), "strategy": a.strategy_name, "symbol": a.symbol,
                         "market": UNIVERSE_BY_SYMBOL.get(a.symbol, {}).get("name", a.symbol), "timeframe": a.timeframe,
                         "account": labels.get(a.account_id), "account_id": str(a.account_id), "active": a.active,
                         "last_scan_at": a.last_scan_at.isoformat() if a.last_scan_at else None, "last_note": a.last_note,
                         "created_at": a.created_at.isoformat()} for a in acts],
    }


@router.post("/trading/strategies")
def switch_on(body: Activate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = db.scalar(select(BacktestRun).where(BacktestRun.id == _uuid(body.run_id), BacktestRun.user_id == user.id))
    if not run:
        raise HTTPException(404, "Test not found.")
    acct = _account(db, user, body.account_id)
    try:
        a = signals.activate(db, user, run, acct)
    except T.TradingError as e:
        _fail(e)
    audit.record(db, "trading.strategy_on", "trading", user.id, {"activation": str(a.id), "run": str(run.id)}, client_ip(request))
    db.commit()
    return {"id": str(a.id)}


@router.delete("/trading/strategies/{sid}")
def switch_off(sid: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.scalar(select(StrategyActivation).where(StrategyActivation.id == _uuid(sid), StrategyActivation.user_id == user.id))
    if not a:
        raise HTTPException(404, "Not found.")
    if a.active:
        signals.deactivate(db, user, a)
        audit.record(db, "trading.strategy_off", "trading", user.id, {"activation": str(a.id)}, client_ip(request))
        db.commit()
    return {"ok": True}


@router.post("/trading/refresh")
def refresh(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The Trading page asks for a check round for this user's trades (at most every 30 seconds)."""
    from app.models import MarketCache
    now = datetime.now(timezone.utc)
    key = f"refresh:{user.id}"
    row = db.get(MarketCache, ("trading", key))
    if row and now - row.fetched_at < timedelta(seconds=30):
        return {"ran": False}
    if row:
        row.fetched_at = now
    else:
        db.add(MarketCache(kind="trading", key=key, payload={}, fetched_at=now))
    db.commit()
    return {"ran": True, **tick.run(db, user.id, seconds=40, now=now)}


@router.get("/cron/trading-tick")
def cron_tick(db: Session = Depends(get_db)):
    """Called by the free outside pinger every few minutes, and by the daily Vercel schedule."""
    return tick.run_public(db, seconds=45)


# ------------------------------------------------------------------ MT5 connector (no cookie; its own code)

def _connector_account(request: Request, db: Session) -> ConnectedAccount:
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    acct = brokers.mt5_account_by_token(db, token)
    if not acct or acct.provider != "mt5":
        raise HTTPException(401, "Connector code not recognised. Copy a new code from the Connections page.")
    return acct


@router.get("/connector/mt5/orders")
def connector_orders(request: Request, db: Session = Depends(get_db)):
    acct = _connector_account(request, db)
    allowed = acct.access_mode in ("demo_trading", "live_trading") and (acct.environment == "demo" or acct.live_unlocked_at is not None)
    orders = T.mt5_pending(db, acct) if allowed else []
    db.commit()
    return {"trading_on": allowed, "orders": orders}


class MT5Result(BaseModel):
    ok: bool
    message: str | None = Field(None, max_length=500)
    ticket: int | None = None
    symbol: str | None = Field(None, max_length=40)
    volume: float | None = None
    price: float | None = None
    stop_loss: float | None = None
    stop_confirmed: bool = False
    closed_again: bool = False
    close_price: float | None = None
    close_profit: float | None = None
    profit: float | None = None
    retcode: int | None = None


@router.post("/connector/mt5/orders/{order_id}/result")
def connector_result(order_id: str, body: MT5Result, request: Request, db: Session = Depends(get_db)):
    acct = _connector_account(request, db)
    r = T.mt5_result(db, acct, order_id, body.model_dump())
    db.commit()
    return r
