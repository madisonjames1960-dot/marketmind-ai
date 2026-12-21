"""Alerts: the bell in the app (notifications table) and, when set up, a phone/computer alert (Web Push).

Web Push uses the browser's own push service with a VAPID key pair (free, no paid service). If the keys are not
set, or sending fails, the bell alert is still saved. A dead subscription (HTTP 404/410) is removed."""
from __future__ import annotations

import json
import logging
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Notification, PushSubscription

log = logging.getLogger("notify")
_sender = None  # tests replace this with a fake: (subscription, payload) -> HTTP status


def push_ready() -> bool:
    s = get_settings()
    return bool(s.vapid_public_key and s.vapid_private_key)


def _send(sub: PushSubscription, payload: str) -> int:
    if _sender is not None:
        return _sender(sub, payload)
    from pywebpush import WebPushException, webpush
    s = get_settings()
    try:
        r = webpush({"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}, data=payload,
                    vapid_private_key=s.vapid_private_key, vapid_claims={"sub": s.vapid_subject}, ttl=3600, timeout=10)
        return getattr(r, "status_code", 201)
    except WebPushException as e:
        return getattr(getattr(e, "response", None), "status_code", 0) or 0
    except Exception:  # never let an alert break the caller
        log.exception("push failed")
        return 0


def push(db: Session, user_id: uuid.UUID, title: str, body: str, link: str | None = None, tag: str | None = None) -> int:
    """Sends a phone/computer alert to every device the user switched on. Returns how many were delivered."""
    if not push_ready():
        return 0
    payload = json.dumps({"title": title[:120], "body": body[:300], "link": link or "/app", "tag": tag})
    sent = 0
    for sub in db.scalars(select(PushSubscription).where(PushSubscription.user_id == user_id)).all():
        status = _send(sub, payload)
        if status in (404, 410):
            db.execute(delete(PushSubscription).where(PushSubscription.id == sub.id))
        elif 200 <= status < 300:
            sent += 1
    return sent


def alert(db: Session, user_id: uuid.UUID, kind: str, title: str, body: str = "", link: str | None = None,
          phone: bool = True, tag: str | None = None) -> None:
    db.add(Notification(user_id=user_id, kind=kind, title=title[:200], body=body[:1000], link=link))
    if phone:
        push(db, user_id, title, body, link, tag)
