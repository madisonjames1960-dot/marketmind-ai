from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.ai.orchestrator import CURRENT_PHASE
from app.ai.router import get_provider
from app.auth.deps import get_current_user
from app.core.db import get_db
from app.models import AIConversation, AuditEvent, User
from app.settings_api.router import MODE_INFO, get_or_create_settings

router = APIRouter(tags=["system"])

MODULES = [
    {"key": "overview", "name": "Overview", "phase": 1},
    {"key": "analyst", "name": "AI Analyst", "phase": 1},
    {"key": "settings", "name": "Settings", "phase": 1},
    {"key": "intelligence", "name": "Market Intelligence", "phase": 2},
    {"key": "outlook", "name": "Weekly Outlook", "phase": 3},
    {"key": "academy", "name": "Academy", "phase": 4},
    {"key": "strategy", "name": "Strategy Lab", "phase": 5},
    {"key": "connections", "name": "Connections", "phase": 6},
    {"key": "portfolio", "name": "Portfolio", "phase": 6},
    {"key": "trading", "name": "Trading", "phase": 7},
    {"key": "risk", "name": "Risk Centre", "phase": 7},
    {"key": "journal", "name": "Journal", "phase": 7},
]


def _weekly(db: Session) -> dict:
    from app.models import WeeklyReport
    r = db.scalar(select(WeeklyReport).order_by(WeeklyReport.generated_at.desc()).limit(1))
    if not r:
        return {"available": False}
    return {"available": True, "generated_at": r.generated_at.isoformat(), "kind": r.kind,
            "top": [{"name": t["name"], "symbol": t["symbol"], "bias": t["bias"], "score": t["score"]} for t in r.payload["top_opportunities"]],
            "no_opportunity_message": r.payload["no_opportunity_message"]}


@router.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception:
        database = "error"
    return {"status": "ok" if database == "ok" else "degraded", "database": database, "time": datetime.now(timezone.utc).isoformat()}


@router.get("/dashboard")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db), provider=Depends(get_provider)):
    s = get_or_create_settings(db, user)
    db.commit()
    conversations = db.scalar(select(func.count()).where(AIConversation.user_id == user.id))
    recent = db.scalars(select(AuditEvent).where(AuditEvent.user_id == user.id).order_by(AuditEvent.created_at.desc()).limit(8)).all()
    return {
        "user": {"full_name": user.full_name},
        "current_phase": CURRENT_PHASE,
        "operating_mode": {"key": s.operating_mode, **MODE_INFO[s.operating_mode]},
        "base_currency": s.base_currency,
        "timezone": s.timezone,
        # No broker is connected until Phase 6 — these are honest empty values, not samples.
        "accounts": {"connected": 0, "equity": None, "available": None, "realised_pl": None, "unrealised_pl": None, "fees": None,
                     "available_in_phase": 6},
        "positions": {"open": 0, "orders": 0, "available_in_phase": 7},
        "strategies": {"active": 0, "available_in_phase": 5},
        "weekly_recommendation": _weekly(db),
        "risk": {"risk_per_trade_pct": s.risk_per_trade_pct, "daily_loss_limit_pct": s.daily_loss_limit_pct,
                 "weekly_loss_limit_pct": s.weekly_loss_limit_pct, "max_positions": s.max_positions, "leverage_enabled": s.leverage_enabled},
        "system": {"database": "ok", "ai_connected": provider is not None, "ai_provider": provider.name if provider else None},
        "conversations": conversations,
        "recent_activity": [{"action": e.action, "time": e.created_at.isoformat()} for e in recent],
        "modules": MODULES,
    }
