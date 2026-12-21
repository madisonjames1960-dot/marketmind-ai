"""Owner-only: approve or block people, open or close sign-ups, set the daily limits for other users,
and decide whether other users may use real money. The owner never sees anyone's keys, chats or files here."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.deps import client_ip, require_owner
from app.core import audit, notify
from app.core.db import get_db
from app.core.platform import platform
from app.models import ConnectedAccount, SessionToken, TradePosition, User

router = APIRouter(prefix="/admin", tags=["admin"])


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _status(u: User) -> str:
    if u.role == "owner":
        return "owner"
    if not u.is_active:
        return "blocked"
    return "approved" if u.approved_at else "waiting"


@router.get("/users")
def users(db: Session = Depends(get_db), _: User = Depends(require_owner)):
    rows = db.scalars(select(User).order_by(User.created_at.desc())).all()
    accts = dict(db.execute(select(ConnectedAccount.user_id, func.count()).group_by(ConnectedAccount.user_id)).all())
    real = dict(db.execute(select(ConnectedAccount.user_id, func.count()).where(ConnectedAccount.access_mode == "live_trading")
                           .group_by(ConnectedAccount.user_id)).all())
    open_ = dict(db.execute(select(TradePosition.user_id, func.count()).where(TradePosition.status.in_(("opening", "open", "closing")))
                            .group_by(TradePosition.user_id)).all())
    out = [{"id": str(u.id), "name": u.full_name, "email": u.email, "status": _status(u), "joined_at": _iso(u.created_at),
            "approved_at": _iso(u.approved_at), "last_login_at": _iso(u.last_login_at), "accounts": accts.get(u.id, 0),
            "real_money_accounts": real.get(u.id, 0), "open_trades": open_.get(u.id, 0)} for u in rows]
    order = {"waiting": 0, "owner": 1, "approved": 2, "blocked": 3}
    out.sort(key=lambda r: order[r["status"]])
    return {"users": out, "waiting": sum(1 for r in out if r["status"] == "waiting")}


def _target(db: Session, user_id: str, owner: User) -> User:
    try:
        import uuid
        u = db.get(User, uuid.UUID(user_id))
    except ValueError:
        u = None
    if u is None:
        raise HTTPException(404, "No such user.")
    if u.id == owner.id or u.role == "owner":
        raise HTTPException(409, "You can't change the owner account here.")
    return u


@router.post("/users/{user_id}/approve")
def approve(user_id: str, request: Request, db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    u = _target(db, user_id, owner)
    if not u.is_active:
        raise HTTPException(409, "This person is blocked. Unblock them first.")
    if u.approved_at is None:
        u.approved_at, u.approved_by = datetime.now(timezone.utc), owner.id
        audit.record(db, "admin.user_approved", "admin", owner.id, {"user": str(u.id)}, client_ip(request))
        notify.alert(db, u.id, "welcome", "Welcome to MarketMind", "The owner approved your account. Start in Research Only mode; "
                     "nothing trades until you choose to.", "/app", phone=False)
        db.commit()
    return {"id": str(u.id), "status": _status(u)}


class ActiveIn(BaseModel):
    active: bool


@router.post("/users/{user_id}/active")
def set_active(user_id: str, body: ActiveIn, request: Request, db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    """Blocking signs the person out everywhere and switches on their emergency stop (no new trades;
    open trades keep their stop-losses). Unblocking lets them sign in again; their emergency stop stays on
    until they switch it off themselves."""
    u = _target(db, user_id, owner)
    if u.is_active == body.active:
        return {"id": str(u.id), "status": _status(u)}
    now = datetime.now(timezone.utc)
    u.is_active = body.active
    if not body.active:
        db.execute(update(SessionToken).where(SessionToken.user_id == u.id, SessionToken.revoked_at.is_(None)).values(revoked_at=now))
        if u.approved_at is not None:
            from app.trading import service as T
            T.set_emergency(db, u, True, close_all=False, reason="Your account was paused by the owner.", now=now)
    audit.record(db, "admin.user_active", "admin", owner.id, {"user": str(u.id), "active": body.active}, client_ip(request))
    db.commit()
    return {"id": str(u.id), "status": _status(u)}


class PlatformIn(BaseModel):
    signups_open: bool
    max_users: int = Field(ge=1, le=10000)
    others_real_money: bool
    signals_on: bool
    limit_ai: int = Field(ge=0, le=1000)
    limit_academy: int = Field(ge=0, le=100)
    limit_lab: int = Field(ge=0, le=100)
    limit_mind: int = Field(ge=0, le=50)


FIELDS = tuple(PlatformIn.model_fields)


def _platform_out(db: Session) -> dict:
    p = platform(db)
    return {**{f: getattr(p, f) for f in FIELDS},
            "users": db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0,
            "phone_alerts_ready": notify.push_ready()}


@router.get("/platform")
def get_platform(db: Session = Depends(get_db), _: User = Depends(require_owner)):
    out = _platform_out(db)
    db.commit()
    return out


@router.put("/platform")
def put_platform(body: PlatformIn, request: Request, db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    p = platform(db)
    before = {f: getattr(p, f) for f in FIELDS}
    for f in FIELDS:
        setattr(p, f, getattr(body, f))
    audit.record(db, "admin.platform", "admin", owner.id, {"before": before, "after": body.model_dump()}, client_ip(request))
    db.commit()
    return _platform_out(db)
