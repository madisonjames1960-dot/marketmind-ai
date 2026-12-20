"""The trade journal: one line for every idea, safety check, decision, order, fill and close.
Rows can't be edited or deleted (database trigger). Written in plain words for the user."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.models import TradeJournal, utcnow

KINDS = {
    "idea": "New trade idea",
    "blocked": "Blocked by the safety checks",
    "waiting": "Waiting for your approval",
    "approved": "Approved",
    "rejected": "Rejected",
    "expired": "Idea expired",
    "order_sent": "Order sent",
    "opened": "Trade opened",
    "stop_confirmed": "Stop-loss confirmed at the broker",
    "stop_missing": "Stop-loss missing at the broker",
    "order_failed": "Order failed",
    "closed": "Trade closed",
    "close_requested": "Close requested",
    "emergency_on": "Emergency stop switched on",
    "emergency_off": "Emergency stop switched off",
    "mode_changed": "Trading mode changed",
    "trading_on": "Trading switched on for an account",
    "trading_off": "Trading switched off for an account",
    "live_unlocked": "Real-money trading unlocked",
    "live_locked": "Real-money trading locked",
    "strategy_on": "Strategy switched on",
    "strategy_off": "Strategy switched off",
    "watcher": "Safety watcher",
    "note": "Note",
}


def write(db: Session, user_id: uuid.UUID, kind: str, summary: str, *, account_id=None, proposal_id=None, position_id=None,
          money: str | None = None, data: dict | None = None) -> TradeJournal:
    row = TradeJournal(user_id=user_id, at=utcnow(), kind=kind if kind in KINDS else "note", account_id=account_id,
                       proposal_id=proposal_id, position_id=position_id, money=money, summary=summary[:2000], data=data or {})
    db.add(row)
    return row


def view(row: TradeJournal) -> dict:
    return {"id": row.id, "at": row.at.isoformat(), "kind": row.kind, "kind_label": KINDS.get(row.kind, row.kind),
            "money": row.money, "summary": row.summary, "account_id": str(row.account_id) if row.account_id else None,
            "proposal_id": str(row.proposal_id) if row.proposal_id else None,
            "position_id": str(row.position_id) if row.position_id else None, "data": row.data}
