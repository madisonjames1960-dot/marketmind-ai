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
              "description": "Practice trades with pretend money on the paper account only."},
    "approval": {"label": "Approval-Based Trading", "unlocks_in_phase": 7, "available": True,
                 "description": "Trade ideas wait for your tap before anything is sent. Works on paper, demo and (once unlocked) real accounts."},
    "autonomous": {"label": "Fully Autonomous", "unlocks_in_phase": 7, "available": True,
                   "description": "Strategy ideas that pass the risk engine are sent without asking — on paper and demo accounts only. "
                                  "Real-money trades always wait for your tap. Needs 5 finished practice trades first."},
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
    modes: dict


class SettingsIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)
    base_currency: Literal["USD", "NGN", "EUR", "GBP", "USDT"] | None = None
    operating_mode: Literal["research", "paper", "approval", "autonomous"] | None = None
    experience_level: Literal["beginner", "intermediate", "advanced"] | None = None
    answer_style: Literal["simple", "detailed"] | None = None
    # Risk limits (Phase 7). Bounds keep a small account safe; the database checks them too.
    risk_per_trade_pct: float | None = Field(default=None, ge=0.05, le=2.0)
    daily_loss_limit_pct: float | None = Field(default=None, ge=0.25, le=10.0)
    weekly_loss_limit_pct: float | None = Field(default=None, ge=0.5, le=20.0)
    monthly_review_pct: float | None = Field(default=None, ge=1.0, le=30.0)
    max_positions: int | None = Field(default=None, ge=1, le=10)
    leverage_enabled: bool | None = None


def _out(user: User, s: UserSettings) -> SettingsOut:
    return SettingsOut(
        full_name=user.full_name, email=user.email, timezone=s.timezone, base_currency=s.base_currency,
        operating_mode=s.operating_mode, experience_level=s.experience_level, answer_style=s.answer_style,
        risk_per_trade_pct=s.risk_per_trade_pct, daily_loss_limit_pct=s.daily_loss_limit_pct,
        weekly_loss_limit_pct=s.weekly_loss_limit_pct, monthly_review_pct=s.monthly_review_pct,
        max_positions=s.max_positions, leverage_enabled=s.leverage_enabled, modes=MODE_INFO,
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

    if body.operating_mode == "autonomous" and s.operating_mode != "autonomous":
        from app.trading.readiness import MIN_PRACTICE_TRADES, practice_trades
        n = practice_trades(db, user.id)
        if n < MIN_PRACTICE_TRADES:
            raise HTTPException(403, f"Fully Autonomous needs {MIN_PRACTICE_TRADES} finished paper or demo trades first (you have {n}).")

    if body.daily_loss_limit_pct is not None and body.weekly_loss_limit_pct is None and body.daily_loss_limit_pct > s.weekly_loss_limit_pct:
        raise HTTPException(422, "The daily loss limit can't be bigger than the weekly one.")
    if body.weekly_loss_limit_pct is not None and body.weekly_loss_limit_pct < (body.daily_loss_limit_pct or s.daily_loss_limit_pct):
        raise HTTPException(422, "The weekly loss limit can't be smaller than the daily one.")

    for field in ("base_currency", "operating_mode", "experience_level", "answer_style", "risk_per_trade_pct", "daily_loss_limit_pct",
                  "weekly_loss_limit_pct", "monthly_review_pct", "max_positions", "leverage_enabled"):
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

    if changes:
        audit.record(db, "settings.updated", "settings", user.id, {"changed": sorted(changes),
                     "risk_values": {k: v for k, v in changes.items() if k in ("risk_per_trade_pct", "daily_loss_limit_pct",
                                     "weekly_loss_limit_pct", "monthly_review_pct", "max_positions", "leverage_enabled")}}, client_ip(request))
        risk_keys = [k for k in changes if k not in ("full_name", "timezone", "base_currency", "experience_level", "answer_style")]
        if risk_keys:
            from app.trading import journal
            journal.write(db, user.id, "settings", "You changed: " + ", ".join(f"{k.replace('_', ' ')} → {changes[k]}" for k in risk_keys) + ".")
    db.commit()
    return _out(user, s)
