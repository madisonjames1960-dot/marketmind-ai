from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user
from app.core.db import get_db
from app.models import User
from app.performance import tracker

router = APIRouter(prefix="/performance", tags=["performance"])


@router.get("")
def performance(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tracker.resolve_due(db, limit=20)
    out = {"accuracy": tracker.accuracy(db, user.id), "strategies": tracker.strategy_health(db, user.id)}
    db.commit()
    return out
