import uuid

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record(
    db: Session,
    action: str,
    category: str,
    user_id: uuid.UUID | None = None,
    details: dict | None = None,
    ip: str | None = None,
) -> None:
    """Add an audit event to the current transaction. Never put secrets in details."""
    db.add(AuditEvent(user_id=user_id, action=action, category=category, details=details or {}, ip_address=ip))
