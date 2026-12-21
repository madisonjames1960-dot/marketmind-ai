"""Signals API. Every approved user sees the same signals; sizes, answers and settings are each user's own."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import client_ip, get_current_user
from app.core import audit
from app.core.db import get_db
from app.core.platform import platform
from app.market.universe import UNIVERSE_BY_SYMBOL
from app.mind import regime
from app.models import MarketCache, Signal, SignalResponse, User, UserSettings
from app.signals import engine
from app.signals.sizing import size_for

router = APIRouter(prefix="/signals", tags=["signals"])
REFRESH_GAP = timedelta(minutes=2)
STATUS_TEXT = {"open": "Open", "target": "Take-profit hit", "stop": "Stop-loss hit", "strategy_exit": "Closed by the strategy",
               "time_limit": "Closed at the time limit", "cancelled": "Cancelled"}


def _settings(db: Session, user: User) -> UserSettings:
    st = db.get(UserSettings, user.id)
    if st is None:
        st = UserSettings(user_id=user.id)
        db.add(st)
        db.flush()
    return st


def view(db: Session, s: Signal, st: UserSettings, resp: SignalResponse | None, now: datetime) -> dict:
    name = UNIVERSE_BY_SYMBOL.get(s.symbol, {}).get("name", s.symbol)
    one_r = abs(s.entry - s.stop_loss)
    drift = one_r * engine.DRIFT_OF_RISK
    return {"id": str(s.id), "symbol": s.symbol, "market": name, "timeframe": s.timeframe, "side": s.side, "entry": s.entry,
            "stop_loss": s.stop_loss, "take_profit": s.take_profit,
            "reward_risk": round(abs(s.take_profit - s.entry) / one_r, 2) if one_r else None,
            "dont_enter_past": round(s.entry + drift if s.side == "buy" else s.entry - drift, 8),
            "regime": s.regime, "regime_label": regime.LABELS.get(s.regime or "", s.regime), "confidence": s.confidence,
            "half_size": (s.size_factor or 1) < 1, "strategy": s.strategy_name, "max_bars": s.max_bars, "reason": s.reason,
            "proof": s.proof, "created_at": s.created_at.isoformat(), "take_by": s.take_by.isoformat(),
            "can_take": engine.take_window_left(s, now), "status": s.status, "status_text": STATUS_TEXT[s.status],
            "result_r": s.result_r, "exit_price": s.exit_price, "closed_at": s.closed_at.isoformat() if s.closed_at else None,
            "my_answer": resp.action if resp else None, "my_size": (resp.size if resp and resp.size else size_for(db, st, s))}


def record(rows: list[Signal]) -> dict:
    done = [s for s in rows if s.status not in ("open", "cancelled") and s.result_r is not None]
    wins = [s for s in done if s.result_r > 0]
    return {"signals": len(rows), "finished": len(done), "open": sum(1 for s in rows if s.status == "open"),
            "wins": len(wins), "losses": len(done) - len(wins),
            "hit_rate_pct": round(len(wins) / len(done) * 100, 1) if done else None,
            "total_r": round(sum(s.result_r for s in done), 2) if done else 0.0,
            "avg_r": round(sum(s.result_r for s in done) / len(done), 2) if done else None}


@router.get("")
def list_signals(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    st = _settings(db, user)
    rows = db.scalars(select(Signal).order_by(Signal.created_at.desc()).limit(60)).all()
    resps = {r.signal_id: r for r in db.scalars(select(SignalResponse).where(SignalResponse.user_id == user.id))}
    items = [view(db, s, st, resps.get(s.id), now) for s in rows]
    all_rows = db.scalars(select(Signal)).all()
    took_ids = {sid for sid, r in resps.items() if r.action == "took"}
    out = {"signals_on": platform(db).signals_on, "balance": st.signal_balance, "risk_pct": st.risk_per_trade_pct,
           "alerts": st.signal_alerts, "current": [i for i in items if i["can_take"]],
           "recent": [i for i in items if not i["can_take"]], "record": record(all_rows),
           "my_record": record([s for s in all_rows if s.id in took_ids]), "markets": engine.markets_view(db, now)}
    db.commit()
    return out


class SettingsIn(BaseModel):
    balance: float | None = Field(default=None, ge=0, le=10_000_000)
    alerts: bool


@router.patch("/settings")
def save_settings(body: SettingsIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    st = _settings(db, user)
    st.signal_balance = body.balance or None
    st.signal_alerts = body.alerts
    audit.record(db, "signals.settings", "signals", user.id, {"balance_set": bool(body.balance), "alerts": body.alerts}, client_ip(request))
    db.commit()
    return {"balance": st.signal_balance, "alerts": st.signal_alerts}


class AnswerIn(BaseModel):
    action: str = Field(pattern="^(took|skipped)$")


def _signal(db: Session, sid: str) -> Signal:
    try:
        s = db.get(Signal, uuid.UUID(sid))
    except ValueError:
        s = None
    if s is None:
        raise HTTPException(404, "No such signal.")
    return s


@router.post("/{sid}/answer")
def answer(sid: str, body: AnswerIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    s = _signal(db, sid)
    st = _settings(db, user)
    r = db.scalar(select(SignalResponse).where(SignalResponse.signal_id == s.id, SignalResponse.user_id == user.id))
    if body.action == "took" and not engine.take_window_left(s, now) and not (r and r.action == "took"):
        raise HTTPException(409, "This signal can't be taken any more. It ran out or already finished.")
    size = size_for(db, st, s)
    if r is None:
        r = SignalResponse(signal_id=s.id, user_id=user.id, action=body.action, size=size if body.action == "took" else {}, at=now)
        db.add(r)
    else:
        r.action, r.at = body.action, now
        if body.action == "took" and not r.size:
            r.size = size
    audit.record(db, f"signals.{body.action}", "signals", user.id, {"signal": str(s.id)}, client_ip(request))
    db.commit()
    return view(db, s, st, r, now)


@router.post("/refresh")
def refresh(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Opening the Signals page asks for a quick check. It runs at most once every 2 minutes for everyone,
    and spends price data only on markets with a proven study or an open signal."""
    now = datetime.now(timezone.utc)
    row = db.get(MarketCache, ("signals", "refresh"))
    if row and now - row.fetched_at < REFRESH_GAP:
        return {"ran": False}
    if row is None:
        db.add(MarketCache(kind="signals", key="refresh", payload={}, fetched_at=now))
    else:
        row.fetched_at = now
    db.commit()
    out = engine.run(db, now, seconds=25)
    return {"ran": True, **{k: out[k] for k in ("new", "closed", "checked")}}
