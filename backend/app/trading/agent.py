"""Work for the MT5 connector on the user's PC (orders to place or close, stops to re-attach),
and recording what it did. The connector also counts as the safety watcher: each check-in is a heartbeat."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers import portfolio as pf, service as brokers
from app.models import ConnectedAccount, TradeOrder, TradePosition, TradeProposal
from app.trading import journal
from app.trading.service import ORDER_LEASE, _mark_closed, settings_of, utcnow

MAX_DEVIATION_PCT = 0.5


def work_for(db: Session, acct: ConnectedAccount, connector_allows: bool) -> dict:
    db.flush()
    st = settings_of(db, acct.user_id)
    can = acct.access_mode in ("demo_trading", "live_trading")
    out = {"trading_allowed": can and connector_allows, "orders": [], "actions": [],
           "note": None if can and connector_allows else
           ("Trading is off for this account in MarketMind (Risk Centre)." if not can else "Trading is off in connector_config.json.")}
    if not out["trading_allowed"]:
        return out
    snap = brokers.latest_snapshot(db, acct.id)
    rate = pf.usd_rate(db, acct.base_currency or "USD") or 1.0
    for o in db.scalars(select(TradeOrder).where(TradeOrder.account_id == acct.id, TradeOrder.status == "queued")
                        .order_by(TradeOrder.created_at)).all():
        if o.action == "open":
            prop = db.get(TradeProposal, o.proposal_id) if o.proposal_id else None
            if st.trading_paused or not prop:
                o.status, o.error = "cancelled", "Trading was stopped before the PC picked it up."
                continue
            item = {"client_order_id": o.client_order_id, "action": "open", "symbol": prop.symbol, "side": prop.side,
                    "risk_amount": round((prop.risk_amount or 0) / rate, 2), "currency": acct.base_currency,
                    "stop_loss": prop.stop_loss, "take_profit": prop.take_profit, "ref_price": prop.entry_price,
                    "max_deviation_pct": MAX_DEVIATION_PCT,
                    "max_notional": None if st.leverage_enabled else (snap.equity if snap else 0.0)}
        else:
            item = {"client_order_id": o.client_order_id, "action": "close", "ticket": (o.payload or {}).get("ticket"),
                    "symbol": (o.payload or {}).get("symbol")}
        o.status, o.lease_until = "sent", utcnow() + ORDER_LEASE
        out["orders"].append(item)
    # Re-attach a missing stop-loss on positions MarketMind opened (it must always sit at the broker).
    by_ticket = {str(p.get("ticket")): p for p in (snap.positions if snap else [])}
    for pos in db.scalars(select(TradePosition).where(TradePosition.account_id == acct.id, TradePosition.status == "open")):
        bp = by_ticket.get(str(pos.broker_ref))
        if bp is not None and not bp.get("stop_loss"):
            out["actions"].append({"type": "set_stop", "ticket": pos.broker_ref, "stop_loss": pos.stop_loss,
                                   "take_profit": pos.take_profit})
            journal.write(db, acct.user_id, "stop_missing", f"{pos.symbol} had no stop-loss at the broker; asking the PC to put it back.",
                          acct.id, pos.proposal_id)
    return out


def record_result(db: Session, acct: ConnectedAccount, r: dict) -> dict:
    o = db.scalar(select(TradeOrder).where(TradeOrder.client_order_id == r["client_order_id"], TradeOrder.account_id == acct.id))
    if not o:
        return {"ok": False, "message": "Unknown order."}
    if o.status not in ("sent", "unknown"):
        return {"ok": True, "message": "Already recorded."}
    o.result = r
    prop = db.get(TradeProposal, o.proposal_id) if o.proposal_id else None
    uid = acct.user_id
    if o.action == "close":
        pos = db.get(TradePosition, o.position_id) if o.position_id else None
        if r.get("ok"):
            o.status = "filled"
            if pos and pos.status != "closed":
                _mark_closed(db, pos, float(r.get("price") or pos.entry_price), (o.payload or {}).get("reason") or "closed by you",
                             r.get("profit"))
        else:
            o.status, o.error = "failed", (r.get("error") or "")[:500]
            if pos:
                pos.status = "open"
            journal.write(db, uid, "close_failed", f"MT5 could not close the position: {o.error}", acct.id, o.proposal_id)
        return {"ok": True}
    if not r.get("ok"):
        o.status, o.error = "rejected", (r.get("error") or "MT5 refused the order.")[:500]
        if prop:
            prop.status = "failed"
        journal.write(db, uid, "rejected", f"MT5 did not place it: {o.error}", acct.id, o.proposal_id, r)
        return {"ok": True}
    if r.get("closed_for_safety"):
        o.status, o.error = "failed", "The stop-loss could not be confirmed, so the PC closed the position straight away."
        if prop:
            prop.status = "failed"
        journal.write(db, uid, "closed_for_safety", o.error, acct.id, o.proposal_id, r)
        return {"ok": True}
    o.status = "filled"
    if prop:
        prop.status = "filled"
    pos = TradePosition(user_id=uid, account_id=acct.id, proposal_id=o.proposal_id,
                        strategy_spec_id=prop.strategy_spec_id if prop else None, symbol=prop.symbol if prop else r.get("broker_symbol", "?"),
                        broker_symbol=r.get("broker_symbol"), broker_ref=str(r.get("ticket")), side=prop.side if prop else "buy",
                        quantity=float(r.get("units") or 0), entry_price=float(r.get("price") or 0),
                        stop_loss=float(r.get("sl") or (prop.stop_loss if prop else 0)), take_profit=prop.take_profit if prop else None,
                        risk_amount=prop.risk_amount if prop else None, currency=acct.base_currency or "USD",
                        stop_verified=bool(r.get("sl_confirmed")))
    db.add(pos)
    journal.write(db, uid, "filled", f"MT5 opened {r.get('volume')} lot(s) {r.get('broker_symbol')} at {r.get('price')} "
                  f"(ticket {r.get('ticket')}), stop-loss {r.get('sl')} confirmed. Money at risk {r.get('risk_money')} {acct.base_currency}.",
                  acct.id, o.proposal_id, r)
    return {"ok": True}
