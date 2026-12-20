"""The paper (pretend-money) account: fills at the live price plus normal costs, and stop-loss / target
checks against live prices. Cash = starting balance + closed results."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers import service as brokers
from app.models import ConnectedAccount, TradePosition
from app.trading import prices


def cash(acct: ConnectedAccount) -> float:
    return float((acct.capabilities or {}).get("paper_cash", 0.0))


def set_cash(acct: ConnectedAccount, value: float) -> None:
    acct.capabilities = {**(acct.capabilities or {}), "paper_cash": round(value, 4)}


def refresh(db: Session, acct: ConnectedAccount) -> None:
    """Write a new snapshot from the open paper positions (prices may be a few minutes old)."""
    open_pos = db.scalars(select(TradePosition).where(TradePosition.account_id == acct.id, TradePosition.status == "open")).all()
    upl, positions = 0.0, []
    for p in open_pos:
        now = prices.price_now(db, p.symbol) or p.entry_price
        side = 1 if p.side == "buy" else -1
        u = (now - p.entry_price) * side * p.quantity * (prices.quote_to_usd(db, p.symbol, now) or 1.0)
        upl += u
        positions.append({"symbol": p.symbol, "side": "long" if side > 0 else "short", "quantity": p.quantity,
                          "entry_price": p.entry_price, "mark_price": now, "unrealized_pl": round(u, 2), "leverage": None,
                          "stop_loss": p.stop_loss, "take_profit": p.take_profit, "wallet": "paper", "ticket": str(p.id)})
    c = cash(acct)
    data = {"currency": "USD", "equity": round(c + upl, 2), "available": round(c, 2), "margin_used": 0.0,
            "unrealized_pl": round(upl, 2), "positions": positions, "open_orders": [], "sections_failed": [],
            "balances": [{"asset": "USD", "free": c, "locked": 0.0, "value": round(c + upl, 2), "wallet": "paper"}]}
    brokers._store_snapshot(db, acct, data, "paper")


def close(db: Session, acct: ConnectedAccount, pos: TradePosition, exit_price: float, reason: str) -> None:
    from app.trading.service import _mark_closed
    _mark_closed(db, pos, exit_price, reason)
    set_cash(acct, cash(acct) + (pos.pnl or 0.0))
    db.flush()
    refresh(db, acct)


def check_stops(db: Session, acct: ConnectedAccount) -> int:
    """Close paper positions whose stop-loss or target was reached. A price past the stop fills at that
    (worse) price, like a real gap."""
    n = 0
    for p in db.scalars(select(TradePosition).where(TradePosition.account_id == acct.id, TradePosition.status == "open")).all():
        now = prices.price_now(db, p.symbol)
        if not now:
            continue
        buy = p.side == "buy"
        if (buy and now <= p.stop_loss) or (not buy and now >= p.stop_loss):
            close(db, acct, p, now, "stop-loss")
            n += 1
        elif p.take_profit and ((buy and now >= p.take_profit) or (not buy and now <= p.take_profit)):
            close(db, acct, p, p.take_profit, "take-profit")
            n += 1
    if n == 0 and db.scalar(select(TradePosition.id).where(TradePosition.account_id == acct.id, TradePosition.status == "open").limit(1)):
        refresh(db, acct)
    return n
