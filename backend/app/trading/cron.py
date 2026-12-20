"""Daily safety sweep (Vercel schedule): expire old ideas, settle stuck orders, check paper stops and loss
limits, look for strategy signals, and check how earlier predictions turned out (Phase 8). Plain code, no AI."""
import hmac

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.logging import log
from app.models import StrategyActivation, TradePosition, TradeProposal, User

router = APIRouter(tags=["cron"])


@router.get("/cron/trading")
def cron(request: Request, db: Session = Depends(get_db)):
    secret = get_settings().cron_secret
    if not secret or not hmac.compare_digest(request.headers.get("authorization", ""), f"Bearer {secret}"):
        raise HTTPException(401, "Not allowed.")
    from app.performance import tracker
    from app.trading import service, signals
    ids = set(db.scalars(select(TradePosition.user_id).where(TradePosition.status != "closed")).all())
    ids |= set(db.scalars(select(TradeProposal.user_id).where(TradeProposal.status.in_(("awaiting_approval", "sent")))).all())
    act_ids = set(db.scalars(select(StrategyActivation.user_id).where(StrategyActivation.enabled.is_(True))).all())
    done = {"monitored": 0, "scanned": 0}
    for uid in ids | act_ids:
        try:
            service.monitor(db, uid, force=True)
            done["monitored"] += 1
            if uid in act_ids:
                signals.scan(db, db.get(User, uid))
                tracker.strategy_health(db, uid)
                done["scanned"] += 1
            db.commit()
        except Exception:
            db.rollback()
            log.exception("trading sweep failed for a user")
    done["predictions"] = tracker.record_weekly_picks(db)
    done["resolved"] = tracker.resolve_due(db)
    db.commit()
    return done
