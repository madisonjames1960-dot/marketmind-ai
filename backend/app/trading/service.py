"""Trading: trade ideas → risk engine → (your approval) → broker, plus closing, monitoring and the emergency stop.

Safety rules that hold everywhere in this file:
- Every idea goes through app.risk.engine.check (plain code, no AI). Blocked = never sent.
- Real-money ideas always wait for the user's tap in the app. Nothing in the AI chat can approve.
- Orders carry a stop-loss held at the broker. An unclear broker answer is never re-sent automatically.
- Everything is written to the append-only journal."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brokers import gateway, portfolio as pf, service as brokers
from app.models import (ConnectedAccount, EncryptedCredential, MarketCache, PredictionRecord, TradeOrder, TradePosition,
                        TradeProposal, User, UserSettings)
from app.risk import engine, markets
from app.trading import journal, prices

APPROVAL_MINUTES = 15
ORDER_LEASE = timedelta(minutes=2)
TRADING_MODES = ("paper", "demo_trading", "live_trading")


class TradingError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_client_id() -> str:
    return "mm" + uuid.uuid4().hex[:28]


def settings_of(db: Session, user_id) -> UserSettings:
    st = db.get(UserSettings, user_id)
    if st is None:
        st = UserSettings(user_id=user_id)
        db.add(st)
        db.flush()
    return st


def limits_of(st: UserSettings) -> engine.Limits:
    return engine.Limits(st.risk_per_trade_pct, st.daily_loss_limit_pct, st.weekly_loss_limit_pct, st.max_positions,
                         st.leverage_enabled, st.live_max_risk_usd, st.live_daily_loss_usd)


def key_can_trade(acct: ConnectedAccount) -> bool:
    if acct.provider == "paper":
        return True
    p = acct.permissions or {}
    return bool(p.get("trade")) and not p.get("withdraw")


# ------------------------------------------------------------------ losses (for the loss limits)

def _day_and_week_start(st: UserSettings) -> tuple[datetime, datetime]:
    """Midnight today and on Monday, in the user's own timezone."""
    try:
        tz = ZoneInfo(st.timezone)
    except Exception:
        tz = timezone.utc
    now = datetime.now(tz)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return day.astimezone(timezone.utc), (day - timedelta(days=now.weekday())).astimezone(timezone.utc)


def losses(db: Session, user_id, st: UserSettings) -> dict:
    """Losses as positive dollar numbers: closed today/this week + what open positions are losing now."""
    db.flush()
    day, week = _day_and_week_start(st)
    rows = db.execute(select(TradePosition, ConnectedAccount.environment, ConnectedAccount.access_mode)
                      .join(ConnectedAccount, ConnectedAccount.id == TradePosition.account_id)
                      .where(TradePosition.user_id == user_id,
                             (TradePosition.status != "closed") | (TradePosition.closed_at >= week))).all()
    out = {"today": 0.0, "week": 0.0, "live_today": 0.0}
    for p, env, mode in rows:
        rate = pf.usd_rate(db, p.currency) or 1.0
        if p.status == "closed":
            pnl = (p.pnl or 0.0) * rate
            if p.closed_at >= week:
                out["week"] += pnl
            if p.closed_at >= day:
                out["today"] += pnl
                if env == "live":
                    out["live_today"] += pnl
        else:
            u = open_pl(db, p) * rate
            out["today"] += u
            out["week"] += u
            if env == "live":
                out["live_today"] += u
    return {k: round(max(0.0, -v), 2) for k, v in out.items()}


def open_pl(db: Session, p: TradePosition) -> float:
    """Open profit/loss in the position's currency. Broker accounts use the broker's own figure."""
    if p.status == "closed":
        return 0.0
    acct = db.get(ConnectedAccount, p.account_id)
    if acct and acct.provider != "paper":
        snap = brokers.latest_snapshot(db, acct.id)
        for bp in (snap.positions if snap else []):
            same = (bp.get("ticket") and bp.get("ticket") == p.broker_ref) or \
                   (not bp.get("ticket") and bp.get("symbol") == p.broker_symbol)
            if same and bp.get("unrealized_pl") is not None:
                return float(bp["unrealized_pl"])
        return 0.0
    now = prices.price_now(db, p.symbol)
    if not now:
        return 0.0
    side = 1 if p.side == "buy" else -1
    return (now - p.entry_price) * side * p.quantity * (prices.quote_to_usd(db, p.symbol, now) or 1.0)


# ------------------------------------------------------------------ account view for the risk engine

def account_for_engine(db: Session, acct: ConnectedAccount) -> engine.Account:
    db.flush()
    snap = brokers.latest_snapshot(db, acct.id)
    rate = pf.usd_rate(db, snap.currency) if snap else None
    equity_usd = (snap.equity or 0.0) * rate if (snap and rate and snap.equity is not None) else None
    if acct.provider == "paper":
        open_n = db.scalar(select(func.count()).select_from(TradePosition).where(
            TradePosition.account_id == acct.id, TradePosition.status != "closed")) or 0
        age = 0.0
    else:
        open_n = len(snap.positions) if snap else 0
        age = (utcnow() - acct.last_sync_at).total_seconds() if acct.last_sync_at else None
    pending = db.scalar(select(func.count()).select_from(TradeOrder).where(
        TradeOrder.account_id == acct.id, TradeOrder.action == "open", TradeOrder.status.in_(("queued", "sent")))) or 0
    return engine.Account(acct.provider, acct.environment, acct.access_mode, equity_usd, age, open_n + pending, key_can_trade(acct))


def _event_soon(db: Session, symbol: str) -> str | None:
    try:
        from app.intelligence import calendar
        from app.market.universe import UNIVERSE_BY_SYMBOL
        ev = calendar.get_events(db).get("events") or []
        now = utcnow()
        soon = [e for e in calendar.events_for(UNIVERSE_BY_SYMBOL[symbol], ev, now, days=1)
                if datetime.fromisoformat(e["time"]) <= now + timedelta(minutes=engine.EVENT_BLOCK_MINUTES)]
        return f"{soon[0]['title']} ({soon[0]['currency']})" if soon else None
    except Exception:
        return None


def _duplicate(db: Session, acct_id, symbol: str, side: str, exclude=None) -> bool:
    db.flush()
    since = utcnow() - timedelta(minutes=engine.DUPLICATE_MINUTES)
    q = select(func.count()).select_from(TradeProposal).where(
        TradeProposal.account_id == acct_id, TradeProposal.symbol == symbol, TradeProposal.side == side,
        TradeProposal.status.in_(("approved", "sent", "filled")), TradeProposal.decided_at >= since)
    if exclude:
        q = q.where(TradeProposal.id != exclude)
    return (db.scalar(q) or 0) > 0


def evaluate(db: Session, prop: TradeProposal, acct: ConnectedAccount, st: UserSettings, automatic: bool) -> engine.Decision:
    a = account_for_engine(db, acct)
    ok, note = markets.allowed(prop.symbol, acct.provider, acct.environment)
    now = prices.price_now(db, prop.symbol)
    q2usd = prices.quote_to_usd(db, prop.symbol, now or prop.entry_price) or None
    risk_usd = (a.equity_usd or 0) * prop.risk_pct / 100 if a.equity_usd else None
    units = engine.size_units(risk_usd, prop.entry_price, prop.stop_loss, q2usd) if (risk_usd and q2usd) else None
    notional = units * prop.entry_price * q2usd if (units and acct.provider != "mt5") else None
    prop.risk_amount = round(risk_usd, 4) if risk_usd else None
    prop.quantity = units if acct.provider != "mt5" else None
    lo = losses(db, prop.user_id, st)
    ctx = engine.Context(st.operating_mode, st.trading_paused, st.paused_reason,
                         (utcnow() - st.watchdog_seen_at).total_seconds() if st.watchdog_seen_at else None,
                         lo["today"], lo["week"], lo["live_today"], now,
                         _duplicate(db, acct.id, prop.symbol, prop.side, exclude=prop.id), _event_soon(db, prop.symbol), automatic)
    idea = engine.Idea(prop.symbol, prop.side, prop.entry_price, prop.stop_loss, prop.take_profit, prop.risk_pct, ok, note,
                       notional, risk_usd)
    return engine.check(idea, a, limits_of(st), ctx)


# ------------------------------------------------------------------ trade ideas

def propose(db: Session, user: User, account_id, symbol: str, side: str, stop_loss: float, take_profit: float,
            risk_pct: float | None, source: str, reason: str = "", confidence: int | None = None,
            strategy_spec_id=None, automatic: bool = False, idempotency_key: str | None = None) -> TradeProposal:
    from app.market.universe import UNIVERSE_BY_SYMBOL
    acct = db.scalar(select(ConnectedAccount).where(ConnectedAccount.id == account_id, ConnectedAccount.user_id == user.id))
    if not acct:
        raise TradingError("Account not found.", 404)
    if symbol not in UNIVERSE_BY_SYMBOL:
        raise TradingError("Unknown market.")
    if idempotency_key:
        old = db.scalar(select(TradeProposal).where(TradeProposal.idempotency_key == idempotency_key))
        if old:
            return old
    st = settings_of(db, user.id)
    entry = prices.price_now(db, symbol)
    if not entry:
        raise TradingError("No live price for this market right now, so no trade idea can be made.")
    prop = TradeProposal(user_id=user.id, account_id=acct.id, symbol=symbol, side=side, entry_price=entry,
                         stop_loss=float(stop_loss), take_profit=float(take_profit),
                         risk_pct=float(risk_pct if risk_pct is not None else st.risk_per_trade_pct), source=source,
                         reason=(reason or "")[:2000], confidence=confidence, strategy_spec_id=strategy_spec_id,
                         idempotency_key=idempotency_key or uuid.uuid4().hex, expires_at=utcnow() + timedelta(minutes=APPROVAL_MINUTES))
    db.add(prop)
    db.flush()
    d = evaluate(db, prop, acct, st, automatic)
    prop.risk_check = d.as_dict()
    who = {"user": "You", "ai": "The AI analyst", "strategy": "A strategy"}[source]
    journal.write(db, user.id, "idea", f"{who} suggested {side.upper()} {symbol} on {acct.label}: stop {stop_loss:g}, target {take_profit:g}, "
                  f"risk {prop.risk_pct:g}%." + (f" Reason: {reason[:300]}" if reason else ""), acct.id, prop.id,
                  {"entry": entry, "confidence": confidence})
    _record_prediction(db, prop)
    if not d.approved:
        prop.status, prop.decided_at, prop.decided_by = "rejected", utcnow(), "risk_engine"
        journal.write(db, user.id, "risk_blocked", "Risk engine blocked it: " + "; ".join(
            f"{c['label']} — {c['detail']}" for c in d.checks if not c["passed"]), acct.id, prop.id, prop.risk_check)
        return prop
    journal.write(db, user.id, "risk_passed", "Risk engine passed all checks.", acct.id, prop.id)
    if d.needs_user_approval:
        prop.status = "awaiting_approval"
        return prop
    prop.status, prop.decided_at, prop.decided_by = "approved", utcnow(), "autonomous"
    journal.write(db, user.id, "approved", "Sent automatically (Fully Autonomous mode, not a real-money account).", acct.id, prop.id)
    execute(db, prop, acct)
    return prop


def _record_prediction(db: Session, prop: TradeProposal) -> None:
    if prop.source == "user":
        return
    db.add(PredictionRecord(user_id=prop.user_id, source="ai_idea" if prop.source == "ai" else "strategy_signal",
                            source_ref=str(prop.id), symbol=prop.symbol, bias="long" if prop.side == "buy" else "short",
                            confidence=prop.confidence, start_price=prop.entry_price, made_at=utcnow(),
                            due_at=utcnow() + timedelta(days=3)))


def approve(db: Session, user: User, proposal_id) -> TradeProposal:
    """Called only from the app's Approve button (a browser request with the web-client header)."""
    prop = _own_proposal(db, user, proposal_id)
    if prop.status != "awaiting_approval":
        raise TradingError("This idea is no longer waiting for approval.")
    acct = db.get(ConnectedAccount, prop.account_id)
    st = settings_of(db, user.id)
    if utcnow() > prop.expires_at:
        prop.status, prop.decided_at, prop.decided_by = "expired", utcnow(), "expired"
        journal.write(db, user.id, "expired", "Idea expired before approval.", acct.id, prop.id)
        return prop
    d = evaluate(db, prop, acct, st, automatic=False)  # check again with fresh prices and limits
    prop.risk_check = d.as_dict()
    if not d.approved:
        prop.status, prop.decided_at, prop.decided_by = "rejected", utcnow(), "risk_engine"
        journal.write(db, user.id, "risk_blocked", "Blocked at approval time: " + "; ".join(
            f"{c['label']} — {c['detail']}" for c in d.checks if not c["passed"]), acct.id, prop.id, prop.risk_check)
        return prop
    prop.status, prop.decided_at, prop.decided_by = "approved", utcnow(), "app_user"
    journal.write(db, user.id, "approved", f"You approved it in the app{' (REAL MONEY)' if acct.environment == 'live' else ''}.",
                  acct.id, prop.id)
    execute(db, prop, acct)
    return prop


def reject(db: Session, user: User, proposal_id) -> TradeProposal:
    prop = _own_proposal(db, user, proposal_id)
    if prop.status not in ("awaiting_approval",):
        raise TradingError("This idea is no longer waiting for approval.")
    prop.status, prop.decided_at, prop.decided_by = "cancelled", utcnow(), "app_user"
    journal.write(db, user.id, "declined", "You declined the idea.", prop.account_id, prop.id)
    return prop


def _own_proposal(db: Session, user: User, proposal_id) -> TradeProposal:
    try:
        pid = uuid.UUID(str(proposal_id))
    except ValueError:
        raise TradingError("Not found.", 404) from None
    p = db.scalar(select(TradeProposal).where(TradeProposal.id == pid, TradeProposal.user_id == user.id))
    if not p:
        raise TradingError("Not found.", 404)
    return p


# ------------------------------------------------------------------ execution

def execute(db: Session, prop: TradeProposal, acct: ConnectedAccount) -> TradeOrder:
    order = TradeOrder(proposal_id=prop.id, account_id=acct.id, action="open", client_order_id=new_client_id(),
                       payload={"symbol": prop.symbol, "side": prop.side, "quantity": prop.quantity, "risk_amount": prop.risk_amount,
                                "stop_loss": prop.stop_loss, "take_profit": prop.take_profit, "ref_price": prop.entry_price})
    db.add(order)
    db.flush()
    if acct.provider == "paper":
        _paper_open(db, prop, acct, order)
    elif acct.provider in markets.CRYPTO_EXCHANGES:
        _gateway_open(db, prop, acct, order)
    elif acct.provider == "mt5":
        order.status = "queued"
        prop.status = "sent"
        journal.write(db, prop.user_id, "queued", "Waiting for the MT5 connector on your PC to place it (it checks every minute).",
                      acct.id, prop.id)
    return order


def _paper_open(db: Session, prop: TradeProposal, acct: ConnectedAccount, order: TradeOrder) -> None:
    from app.trading import paper
    now = prices.price_now(db, prop.symbol) or prop.entry_price
    fill = now + (prices.half_spread(prop.symbol, now) * (1 if prop.side == "buy" else -1))
    pos = TradePosition(user_id=prop.user_id, account_id=acct.id, proposal_id=prop.id, strategy_spec_id=prop.strategy_spec_id,
                        symbol=prop.symbol, broker_symbol=prop.symbol, side=prop.side, quantity=prop.quantity or 0.0,
                        entry_price=fill, stop_loss=prop.stop_loss, take_profit=prop.take_profit, risk_amount=prop.risk_amount,
                        currency="USD", stop_verified=True)
    db.add(pos)
    order.status, order.result = "filled", {"fill_price": fill, "quantity": pos.quantity}
    prop.status = "filled"
    journal.write(db, prop.user_id, "filled", f"Paper trade opened at {fill:g} (size {pos.quantity:.6g}). Stop {prop.stop_loss:g}, target {prop.take_profit:g}.",
                  acct.id, prop.id)
    db.flush()
    paper.refresh(db, acct)


def _gateway_open(db: Session, prop: TradeProposal, acct: ConnectedAccount, order: TradeOrder) -> None:
    cred = db.get(EncryptedCredential, acct.id)
    if not cred:
        order.status, order.error, prop.status = "failed", "No API key saved.", "failed"
        journal.write(db, prop.user_id, "failed", "No API key saved for this account.", acct.id, prop.id)
        return
    sym = markets.exchange_symbol(prop.symbol, acct.provider)
    payload = {"action": "open", "symbol": sym, "side": prop.side, "quantity": prop.quantity, "ref_price": prop.entry_price,
               "stop_loss": prop.stop_loss, "take_profit": prop.take_profit, "client_order_id": order.client_order_id}
    order.status, order.lease_until = "sent", utcnow() + ORDER_LEASE
    db.flush()
    try:
        ans = gateway.send_order(acct.provider, acct.environment, cred.sealed, payload)
    except gateway.GatewayUnavailable as e:
        order.status, order.error, prop.status = "unknown", str(e)[:500], "sent"
        journal.write(db, prop.user_id, "unknown", f"No clear answer ({e}). It will NOT be resent. Check the account; the next sync shows what happened.",
                      acct.id, prop.id)
        return
    if not ans.get("ok"):
        status = "unknown" if ans.get("error") == "unknown" else "rejected"
        order.status, order.error = status, (ans.get("message") or "")[:500]
        prop.status = "sent" if status == "unknown" else "failed"
        journal.write(db, prop.user_id, status, f"{acct.provider.title()} said: {order.error}", acct.id, prop.id)
        return
    r = ans["result"]
    order.result = r
    if r.get("closed_for_safety"):
        order.status, prop.status = "failed", "failed"
        order.error = "The stop-loss could not be confirmed, so the position was closed straight away."
        journal.write(db, prop.user_id, "closed_for_safety", order.error, acct.id, prop.id, r)
        return
    order.status, prop.status = "filled", "filled"
    pos = TradePosition(user_id=prop.user_id, account_id=acct.id, proposal_id=prop.id, strategy_spec_id=prop.strategy_spec_id,
                        symbol=prop.symbol, broker_symbol=sym, broker_ref=str(r.get("broker_order_id") or ""), side=prop.side,
                        quantity=float(r.get("filled_qty") or prop.quantity or 0), entry_price=float(r.get("fill_price") or prop.entry_price),
                        stop_loss=float(r.get("stop_price") or prop.stop_loss), take_profit=prop.take_profit,
                        risk_amount=prop.risk_amount, currency="USD", stop_verified=bool(r.get("stop_verified")))
    db.add(pos)
    journal.write(db, prop.user_id, "filled", f"{acct.provider.title()} filled {pos.quantity:.6g} {sym} at {pos.entry_price:g}. "
                  f"Stop-loss {pos.stop_loss:g} confirmed at the exchange.", acct.id, prop.id, r)


# ------------------------------------------------------------------ closing

def close_position(db: Session, user: User, position_id, reason: str = "closed by you") -> TradePosition:
    try:
        pid = uuid.UUID(str(position_id))
    except ValueError:
        raise TradingError("Not found.", 404) from None
    pos = db.scalar(select(TradePosition).where(TradePosition.id == pid, TradePosition.user_id == user.id))
    if not pos:
        raise TradingError("Not found.", 404)
    if pos.status != "open":
        raise TradingError("This position is already closing or closed.")
    acct = db.get(ConnectedAccount, pos.account_id)
    if acct.provider == "paper":
        from app.trading import paper
        now = prices.price_now(db, pos.symbol)
        if not now:
            raise TradingError("No live price right now, try again in a minute.")
        paper.close(db, acct, pos, now - prices.half_spread(pos.symbol, now) * (1 if pos.side == "buy" else -1), reason)
        return pos
    order = TradeOrder(account_id=acct.id, position_id=pos.id, action="close", client_order_id=new_client_id(),
                       payload={"symbol": pos.broker_symbol, "ticket": pos.broker_ref, "reason": reason})
    db.add(order)
    pos.status = "closing"
    if acct.provider == "mt5":
        order.status = "queued"
        journal.write(db, user.id, "close_queued", f"Close of {pos.symbol} queued for the MT5 connector ({reason}).", acct.id, pos.proposal_id)
        return pos
    cred = db.get(EncryptedCredential, acct.id)
    try:
        ans = gateway.send_order(acct.provider, acct.environment, cred.sealed if cred else "",
                                 {"action": "close", "symbol": pos.broker_symbol, "client_order_id": order.client_order_id})
    except gateway.GatewayUnavailable as e:
        ans = {"ok": False, "error": "unknown", "message": str(e)}
    if ans.get("ok"):
        order.status, order.result = "filled", ans["result"]
        exit_price = ans["result"].get("exit_price") or prices.price_now(db, pos.symbol) or pos.entry_price
        _mark_closed(db, pos, float(exit_price), reason)
    else:
        order.status, order.error = ("unknown" if ans.get("error") == "unknown" else "failed"), (ans.get("message") or "")[:500]
        pos.status = "open"
        journal.write(db, user.id, "close_failed", f"Could not close {pos.symbol}: {order.error}. The stop-loss at the exchange still protects it.",
                      acct.id, pos.proposal_id)
    return pos


def _mark_closed(db: Session, pos: TradePosition, exit_price: float, reason: str, pnl: float | None = None) -> None:
    side = 1 if pos.side == "buy" else -1
    if pnl is None:
        pnl = (exit_price - pos.entry_price) * side * pos.quantity * (prices.quote_to_usd(db, pos.symbol, exit_price) or 1.0)
    pos.status, pos.closed_at, pos.exit_price, pos.pnl, pos.close_reason = "closed", utcnow(), exit_price, round(pnl, 4), reason[:40]
    journal.write(db, pos.user_id, "closed", f"{pos.symbol} closed at {exit_price:g} ({reason}). Result {pnl:+.2f} {pos.currency}.",
                  pos.account_id, pos.proposal_id, {"pnl": pnl})


def reconcile_broker_positions(db: Session, acct: ConnectedAccount) -> int:
    """After a broker sync: MarketMind positions the broker no longer shows were closed there (stop, target or by hand)."""
    snap = brokers.latest_snapshot(db, acct.id)
    if not snap or acct.provider == "paper":
        return 0
    n = 0
    for pos in db.scalars(select(TradePosition).where(TradePosition.account_id == acct.id, TradePosition.status.in_(("open", "closing")))):
        if acct.provider == "mt5":
            still = any(str(p.get("ticket")) == str(pos.broker_ref) for p in snap.positions)
        else:
            still = any(p.get("symbol") == pos.broker_symbol for p in snap.positions)
        if still or (utcnow() - pos.opened_at) < timedelta(seconds=20):
            continue
        from app.models import BrokerTrade
        rows = db.scalars(select(BrokerTrade).where(BrokerTrade.account_id == acct.id, BrokerTrade.executed_at >= pos.opened_at,
                                                    BrokerTrade.realized_pl.is_not(None))).all()
        if acct.provider == "mt5":
            mine = [t for t in rows if t.broker_trade_id.endswith(f"-p{pos.broker_ref}")]
        else:
            mine = [t for t in rows if t.symbol == pos.broker_symbol]
        pnl = sum(t.realized_pl or 0 for t in mine) if mine else None
        exit_price = mine[0].price if mine and mine[0].price else (prices.price_now(db, pos.symbol) or pos.entry_price)
        _mark_closed(db, pos, float(exit_price), "closed at the broker", pnl)
        n += 1
    return n


# ------------------------------------------------------------------ emergency stop + monitoring

def emergency_stop(db: Session, user: User, reason: str, close_all: bool = False) -> dict:
    st = settings_of(db, user.id)
    st.trading_paused, st.paused_reason, st.paused_at = True, reason[:300], utcnow()
    cancelled = 0
    for p in db.scalars(select(TradeProposal).where(TradeProposal.user_id == user.id,
                                                    TradeProposal.status.in_(("awaiting_approval", "approved")))):
        p.status, p.decided_at, p.decided_by = "cancelled", utcnow(), "emergency_stop"
        cancelled += 1
    for o in db.scalars(select(TradeOrder).join(ConnectedAccount, ConnectedAccount.id == TradeOrder.account_id)
                        .where(ConnectedAccount.user_id == user.id, TradeOrder.status == "queued", TradeOrder.action == "open")):
        o.status, o.error = "cancelled", "Emergency stop"
        cancelled += 1
    journal.write(db, user.id, "emergency_stop", f"EMERGENCY STOP: {reason}. {cancelled} waiting idea(s)/order(s) cancelled.")
    closed = []
    if close_all:
        for pos in db.scalars(select(TradePosition).where(TradePosition.user_id == user.id, TradePosition.status == "open")).all():
            try:
                close_position(db, user, pos.id, "emergency stop")
                closed.append(pos.symbol)
            except TradingError as e:
                journal.write(db, user.id, "close_failed", f"Emergency close of {pos.symbol} failed: {e.message}", pos.account_id)
    from app.models import Notification
    db.add(Notification(user_id=user.id, kind="emergency_stop", title="Trading stopped",
                        body=f"{reason}. No new trades until you switch trading back on in the Risk Centre.", link="/app/risk"))
    return {"cancelled": cancelled, "closing": closed}


def resume(db: Session, user: User) -> None:
    st = settings_of(db, user.id)
    st.trading_paused, st.paused_reason, st.paused_at = False, None, None
    journal.write(db, user.id, "resumed", "You switched trading back on.")


def monitor(db: Session, user_id, force: bool = False) -> dict:
    """The safety check that runs on every PC check-in, when trading pages open, and daily. No AI involved."""
    db.flush()
    key = f"monitor:{user_id}"
    row = db.scalar(select(MarketCache).where(MarketCache.kind == "monitor", MarketCache.key == key))
    if row and not force and (utcnow() - row.fetched_at) < timedelta(seconds=30):
        return {"skipped": True}
    if row:
        row.fetched_at = utcnow()
    else:
        db.add(MarketCache(kind="monitor", key=key, payload={}, fetched_at=utcnow()))
    out = {"expired": 0, "unknown_orders": 0, "paper_closed": 0, "paused": None}
    now = utcnow()
    for p in db.scalars(select(TradeProposal).where(TradeProposal.user_id == user_id, TradeProposal.status == "awaiting_approval",
                                                    TradeProposal.expires_at < now)):
        p.status, p.decided_at, p.decided_by = "expired", now, "expired"
        journal.write(db, user_id, "expired", "Idea expired: not approved within 15 minutes.", p.account_id, p.id)
        out["expired"] += 1
    for o in db.scalars(select(TradeOrder).join(ConnectedAccount, ConnectedAccount.id == TradeOrder.account_id)
                        .where(ConnectedAccount.user_id == user_id, TradeOrder.status == "sent", TradeOrder.lease_until < now)):
        o.status = "unknown"
        o.error = "No answer from the connector or broker in time. Not resent; check the account."
        journal.write(db, user_id, "unknown", o.error, o.account_id, o.proposal_id)
        out["unknown_orders"] += 1
    from app.trading import paper
    for acct in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user_id, ConnectedAccount.provider == "paper")):
        out["paper_closed"] += paper.check_stops(db, acct)
    st = settings_of(db, user_id)
    if not st.trading_paused:
        lo = losses(db, user_id, st)
        eq = 0.0
        for a in db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user_id,
                                                           ConnectedAccount.access_mode.in_(TRADING_MODES))):
            ae = account_for_engine(db, a)
            eq += ae.equity_usd or 0.0
        reason = None
        if eq > 0 and lo["today"] >= eq * st.daily_loss_limit_pct / 100:
            reason = f"Daily loss limit reached (${lo['today']:,.2f})"
        elif eq > 0 and lo["week"] >= eq * st.weekly_loss_limit_pct / 100:
            reason = f"Weekly loss limit reached (${lo['week']:,.2f})"
        elif lo["live_today"] >= st.live_daily_loss_usd:
            reason = f"Real-money daily loss cap reached (${lo['live_today']:,.2f})"
        if reason:
            user = db.get(User, user_id)
            emergency_stop(db, user, reason + " — stopped automatically by the risk engine")
            out["paused"] = reason
    return out


def watchdog_checkin(db: Session, user_id) -> None:
    settings_of(db, user_id).watchdog_seen_at = utcnow()

