"""Platform-wide settings the owner controls (Admin page), and the daily limits for other users.

The owner is the one account with role "owner". Everyone else is a "member" and needs the owner's approval
before they can sign in. Each user's own data stays private: every query is limited to the signed-in user."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (AcademySource, AIConversation, AIMessage, BacktestRun, MindRun, PlatformSettings, User)

LIMIT_TEXT = {
    "ai": ("limit_ai", "AI questions"),
    "academy": ("limit_academy", "Academy items"),
    "lab": ("limit_lab", "Strategy Lab tests"),
    "mind": ("limit_mind", "Market Mind studies"),
}


def platform(db: Session) -> PlatformSettings:
    p = db.get(PlatformSettings, 1)
    if p is None:
        p = PlatformSettings(id=1)
        db.add(p)
        db.flush()
    return p


def is_owner(user: User) -> bool:
    return user.role == "owner"


def owner(db: Session) -> User | None:
    return db.scalar(select(User).where(User.role == "owner", User.is_active.is_(True)).order_by(User.created_at).limit(1))


def real_money_allowed(db: Session, user: User) -> bool:
    return is_owner(user) or bool(platform(db).others_real_money)


def _today() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def used_today(db: Session, user: User, kind: str) -> int:
    since = _today()
    if kind == "ai":
        return db.scalar(select(func.count()).select_from(AIMessage).join(AIConversation, AIConversation.id == AIMessage.conversation_id)
                         .where(AIConversation.user_id == user.id, AIMessage.role == "user", AIMessage.created_at >= since)) or 0
    model = {"academy": AcademySource, "lab": BacktestRun, "mind": MindRun}[kind]
    return db.scalar(select(func.count()).select_from(model).where(model.user_id == user.id, model.created_at >= since)) or 0


def limits_view(db: Session, user: User) -> dict:
    p = platform(db)
    out = {}
    for kind, (col, label) in LIMIT_TEXT.items():
        out[kind] = {"label": label, "limit": None if is_owner(user) else getattr(p, col), "used": used_today(db, user, kind)}
    return out


def check_limit(db: Session, user: User, kind: str) -> None:
    """Raises 429 when a member has used today's allowance. The owner has no limit."""
    if is_owner(user):
        return
    col, label = LIMIT_TEXT[kind]
    limit = getattr(platform(db), col)
    if used_today(db, user, kind) >= limit:
        raise HTTPException(429, f"You've used today's {limit} {label}. It starts again at midnight (UTC)."
                            if limit else f"{label} are switched off for your account right now.")
