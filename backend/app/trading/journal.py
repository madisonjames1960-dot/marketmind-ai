"""The trade journal. Append-only: the database refuses edits and deletes."""
import uuid

from sqlalchemy.orm import Session

from app.models import JournalEntry


def write(db: Session, user_id: uuid.UUID, kind: str, message: str, account_id=None, proposal_id=None, data: dict | None = None) -> None:
    db.add(JournalEntry(user_id=user_id, account_id=account_id, proposal_id=proposal_id, kind=kind, message=message[:2000],
                        data=data or {}))
