from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import client_ip, get_current_user
from app.core import audit
from app.core.db import get_db
from app.models import User, UserSettings

router = APIRouter(prefix="/settings", tags=["settings"])

CURRENCIES = ("USD", "NGN", "EUR", "GBP", "USDT")

# Which phase unlocks each operating mode. Modes stay locked until their phase
# is built AND has passed its safety tests.
MODE_INFO = {
    "research": {"label": "Research Only", "unlocks_in_phase": 1, "available": True,
                 "description": "Analysis and reports. No orders are placed."},
    "paper": {"label": "Paper Trading", "unlocks_in_phase": 7, "available": True,
              "description": "Practice trades with pretend money on your paper account only."},
    "approval": {"label": "Approval-Based Trading", "unlocks_in_phase": 7, "available": True,
                 "description": "Ideas come from you, the AI or a tested strategy. Every trade needs your tap in the app."},
    "autonomous": {"label": "Fully Autonomous", "unlocks_in_phase": 7, "available": True,
                   "description": "Strategies that passed the Lab may place their own trades on paper and demo accounts. "
                                  "Real money always needs your tap."},
}


class SettingsOut(BaseModel):
    full_name: str
    email: str
    timezone: str
    base_currency: str
    operating_mode: str
    experience_level: str
    answer_style: str
    risk_per_trade_pct: float
    daily_loss_limit_pct: float
    weekly_loss_limit_pct: float
    monthly_review_pct: float
    max_positions: int
    leverage_enabled: bool
    emergency_stop: bool = False
    live_max_risk_usd: float = 2.0
    live_daily_loss_usd: float = 5.0
    modes: dict


class SettingsIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)
    base_currency: Literal["USD", "NGN", "EUR", "GBP", "USDT"] | None = None
    operating_mode: Literal["research", "paper", "approval", "autonomous"] | None = None
    experience_level: Literal["beginner", "intermediate", "advanced"] | None = None
    answer_style: Literal["simple", "detailed"] | None = None


def _out(user: User, s: UserSettings) -> SettingsOut:
    return SettingsOut(
        full_name=user.full_name, email=user.email, timezone=s.timezone, base_currency=s.base_currency,
        operating_mode=s.operating_mode, experience_level=s.experience_level, answer_style=s.answer_style,
        risk_per_trade_pct=s.risk_per_trade_pct, daily_loss_limit_pct=s.daily_loss_limit_pct,
        weekly_loss_limit_pct=s.weekly_loss_limit_pct, monthly_review_pct=s.monthly_review_pct,
        max_positions=s.max_positions, leverage_enabled=s.leverage_enabled, emergency_stop=bool(s.emergency_stop),
        live_max_risk_usd=s.live_max_risk_usd, live_daily_loss_usd=s.live_daily_loss_usd, modes=MODE_INFO,
    )


def get_or_create_settings(db: Session, user: User) -> UserSettings:
    if user.settings is None:
        user.settings = UserSettings()
        db.flush()
    return user.settings


@router.get("", response_model=SettingsOut)
def read_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_or_create_settings(db, user)
    db.commit()
    return _out(user, s)


@router.patch("", response_model=SettingsOut)
def update_settings(body: SettingsIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_or_create_settings(db, user)
    changes: dict = {}

    if body.timezone is not None:
        try:
            ZoneInfo(body.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(422, "That timezone is not recognised.")
        changes["timezone"] = body.timezone

    if body.operating_mode is not None and not MODE_INFO[body.operating_mode]["available"]:
        info = MODE_INFO[body.operating_mode]
        raise HTTPException(
            403, f"{info['label']} is locked until Phase {info['unlocks_in_phase']} is built and passes its safety tests."
        )

    for field in ("base_currency", "operating_mode", "experience_level", "answer_style"):
        value = getattr(body, field)
        if value is not None:
            changes[field] = value

    for k, v in changes.items():
        if getattr(s, k) != v:
            setattr(s, k, v)
        else:
            changes[k] = None
    changes = {k: v for k, v in changes.items() if v is not None}

    if body.full_name is not None:
        name = " ".join(body.full_name.split())
        if name != user.full_name:
            user.full_name = name
            changes["full_name"] = name

    if "operating_mode" in changes:
        from app.trading import journal
        journal.write(db, user.id, "mode_changed", f"Trading mode changed to {MODE_INFO[changes['operating_mode']]['label']}.")
    if changes:
        audit.record(db, "settings.updated", "settings", user.id, {"changed": sorted(changes)}, client_ip(request))
    db.commit()
    return _out(user, s)
