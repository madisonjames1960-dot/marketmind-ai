"""Things about the signed-in user's own account: today's limits and phone/computer alerts."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user
from app.core import notify
from app.core.config import get_settings
from app.core.db import get_db
from app.core.platform import limits_view
from app.models import PushSubscription, User

router = APIRouter(prefix="/me", tags=["me"])
MAX_DEVICES = 10


@router.get("/limits")
def my_limits(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    out = limits_view(db, user)
    db.commit()
    return out


@router.get("/push")
def push_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    n = db.scalar(select(func.count()).select_from(PushSubscription).where(PushSubscription.user_id == user.id)) or 0
    return {"ready": notify.push_ready(), "public_key": get_settings().vapid_public_key or None, "devices": n}


class SubIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)
    p256dh: str = Field(min_length=10, max_length=200)
    auth: str = Field(min_length=4, max_length=100)


@router.post("/push", status_code=201)
def push_subscribe(body: SubIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not notify.push_ready():
        raise HTTPException(503, "Phone alerts aren't set up on the server yet.")
    if not body.endpoint.startswith("https://"):
        raise HTTPException(422, "That isn't a browser push address.")
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if sub and sub.user_id != user.id:  # the same browser now belongs to someone else: move it
        db.delete(sub)
        db.flush()
        sub = None
    if sub is None:
        n = db.scalar(select(func.count()).select_from(PushSubscription).where(PushSubscription.user_id == user.id)) or 0
        if n >= MAX_DEVICES:
            raise HTTPException(409, f"You already get alerts on {MAX_DEVICES} devices. Switch one off first.")
        db.add(PushSubscription(user_id=user.id, endpoint=body.endpoint, p256dh=body.p256dh, auth=body.auth,
                                user_agent=(request.headers.get("user-agent") or "")[:300]))
    else:
        sub.p256dh, sub.auth = body.p256dh, body.auth
    db.commit()
    return {"ok": True}


class UnsubIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)


@router.post("/push/off", status_code=204)
def push_unsubscribe(body: UnsubIn, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.execute(delete(PushSubscription).where(PushSubscription.user_id == user.id, PushSubscription.endpoint == body.endpoint))
    db.commit()
    response.status_code = 204
    return response


@router.post("/push/test")
def push_test(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sent = notify.push(db, user.id, "MarketMind test alert", "Phone alerts work on this device.", "/app/signals", tag="test")
    db.commit()
    return {"sent": sent}
