"""Trading: trade ideas, safety checks, approvals, placing and closing trades, emergency stop and the
real-money unlock.

The order of every trade is fixed:  idea → risk engine (plain code) → approval → order → journal.
- Nothing reaches an account unless the risk engine passes it, checked again with a fresh price at approval.
- Approval comes from the user's tap in the app. In Fully Autonomous mode a passed strategy may approve its
  own idea on a PAPER or DEMO account only. Real-money ideas always need the user's tap. The AI chat can only
  create ideas; there is no code path from chat to approval.
- Crypto exchange trades are buy-only spot trades; the gateway places the stop-loss at the exchange right
  after the buy, checks it is there, and sells again at once if it isn't.
- MT5 trades are queued for the connector on the user's PC, which sends each order with its stop-loss
  attached and checks it after the fill.
- Every step is written to the journal, which can't be edited."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brokers import gateway
from app.brokers import service as brokers
from app.core.security import verify_password
from app.market.universe import UNIVERSE_BY_SYMBOL
from app.models import (ConnectedAccount, EncryptedCredential, Notification, TradeOrder, TradePosition, TradeProposal,
                        User, UserSettings)
from app.strategy import costs as C
from app.trading import journal, markets, prices
from app.trading.risk import NEWS_BLOCK_MINUTES, RiskInput, check

PROPOSAL_LIFETIME = {"you": timedelta(minutes=10), "ai": timedelta(hours=2), "strategy": timedelta(hours=2), "mind": timedelta(hours=2)}
WATCHER_WINDOW = timedelta(minutes=3)
CHECK_EVERY = {"crypto": timedelta(minutes=5), "other": timedelta(minutes=15)}
MT5_PICKUP_LIMIT = timedelta(minutes=10)
MT5_FRESH = timedelta(minutes=3)
CRYPTO_FRESH = timedelta(minutes=2)
LIVE_UNLOCK_MIN_TRADES = 5
LIVE_CONFIRM_TEXT = "I understand this uses real money"
MAX_WAITING = 20


class TradingError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ small helpers

def settings_of(db: Session, user: User) -> UserSettings:
    if user.settings is None:
        user.settings = UserSettings()
        db.flush()
    return user.settings


def _tz(st: UserSettings) -> ZoneInfo:
    try:
        return ZoneInfo(st.timezone or "Africa/Lagos")
    except ZoneInfoNotFoundError:
        return ZoneInfo("Africa/Lagos")


def period_starts(st: UserSettings, now: datetime) -> tuple[datetime, datetime]:
    """Start of today and of this week (Monday) in the user's own time zone, as UTC times."""
    local = now.astimezone(_tz(st))
    day = datetime.combine(local.date(), time(0), tzinfo=local.tzinfo)
    week = day - timedelta(days=local.weekday())
    return day.astimezone(timezone.utc), week.astimezone(timezone.utc)


def account_of(db: Session, user: User, account_id) -> ConnectedAccount:
    try:
        aid = account_id if isinstance(account_id, uuid.UUID) else uuid.UUID(str(account_id))
    except ValueError:
        raise TradingError("Account not found.", 404) from None
    a = db.scalar(select(ConnectedAccount).where(ConnectedAccount.id == aid, ConnectedAccount.user_id == user.id))
    if not a:
        raise TradingError("Account not found.", 404)
    return a


def _direction(side: str) -> int:
    return 1 if side == "buy" else -1


def _usd_rate(db: Session, symbol: str, price: float) -> float | None:
    """1 unit of this market's quote currency in US dollars."""
    q = C.quote_currency(symbol)
    if q in ("USD", "USDT", "USDC"):
        return 1.0
    if symbol.startswith("USD") and price:
        return 1.0 / price  # USD/JPY: money is in yen; divide by the pair's own price
    pair = C.conversion_pair(symbol)
    if not pair:
        return None
    sym, invert = pair
    got = prices.fresh_quote(db, sym) if sym in UNIVERSE_BY_SYMBOL else {}
    p = got.get("price")
    if not p:
        return None
    return 1.0 / p if invert else p


def watcher_status(db: Session, user_id: uuid.UUID, now: datetime | None = None) -> dict:
    """The safety watcher is the MT5 connector on the user's PC, which checks in about every minute."""
    now = now or utcnow()
    last = db.scalar(select(func.max(ConnectedAccount.last_sync_at)).where(
        ConnectedAccount.user_id == user_id, ConnectedAccount.provider == "mt5"))
    online = bool(last and now - last <= WATCHER_WINDOW)
    return {"online": online, "last_seen": last.isoformat() if last else None,
            "minutes_ago": round((now - last).total_seconds() / 60, 1) if last else None,
            "has_connector": last is not None}


def events_soon(db: Session, m: dict, now: datetime) -> tuple[list[str], str | None]:
    if m["asset_class"] == "crypto":
        return [], None
    try:
        from app.intelligence.calendar import events_for, get_events
        evs = events_for(m, get_events(db)["events"], now, days=1)
    except Exception as e:  # calendar down: don't invent news, but say the check couldn't run
        return [], f"News check unavailable ({type(e).__name__})."
    soon = [e for e in evs if datetime.fromisoformat(e["time"]) - now <= timedelta(minutes=NEWS_BLOCK_MINUTES)]
    return [f"{e['currency']} {e.get('title') or e.get('event') or 'event'} at {datetime.fromisoformat(e['time']).strftime('%H:%M')} UTC"
            for e in soon], None


# ------------------------------------------------------------------ account money

def _latest(db: Session, acct: ConnectedAccount):
    return brokers.latest_snapshot(db, acct.id)


def open_positions(db: Session, account_id: uuid.UUID) -> list[TradePosition]:
    return list(db.scalars(select(TradePosition).where(TradePosition.account_id == account_id,
                                                       TradePosition.status.in_(("opening", "open", "closing")))))


def unrealized(db: Session, pos: TradePosition) -> float | None:
    if pos.status not in ("open", "closing") or not pos.entry_price or not pos.last_price or pos.quantity is None:
        return None
    if pos.provider == "mt5":
        return (pos.broker_refs or {}).get("profit")
    rate = (pos.broker_refs or {}).get("usd_rate") or 1.0
    return round((pos.last_price - pos.entry_price) * pos.quantity * _direction(pos.side) * rate, 2)


def account_state(db: Session, acct: ConnectedAccount, now: datetime | None = None) -> dict:
    now = now or utcnow()
    snap = _latest(db, acct)
    if acct.provider == "paper":
        balance = _paper_balance(db, acct.id) if snap else None
        open_pl = sum(unrealized(db, p) or 0.0 for p in open_positions(db, acct.id))
        equity = None if balance is None else round(balance + open_pl, 2)
        spendable = None if balance is None else round(balance - sum(
            (p.entry_price or 0) * (p.quantity or 0) * ((p.broker_refs or {}).get("usd_rate") or 1.0)
            for p in open_positions(db, acct.id)), 2)
        return {"equity": equity, "balance": balance, "spendable": spendable, "currency": "USD", "fresh": balance is not None,
                "connected": acct.status == "connected"}
    limit = MT5_FRESH if acct.provider == "mt5" else timedelta(minutes=30)
    fresh = bool(acct.last_sync_at and now - acct.last_sync_at <= limit)
    spendable = None
    if acct.provider in markets.CRYPTO_EXCHANGES and snap:
        spendable = sum(b.get("free") or 0 for b in snap.balances or [] if b.get("wallet") == "spot" and b.get("asset") in ("USDT",))
    return {"equity": snap.equity if snap else None, "balance": snap.equity if snap else None, "spendable": spendable,
            "currency": (snap.currency if snap else acct.base_currency) or "USD", "fresh": fresh,
            "connected": acct.status == "connected"}


def pl_since(db: Session, acct: ConnectedAccount, since: datetime) -> float:
    closed = db.scalar(select(func.coalesce(func.sum(TradePosition.pnl), 0.0)).where(
        TradePosition.account_id == acct.id, TradePosition.status == "closed", TradePosition.closed_at >= since)) or 0.0
    return float(closed) + sum(min(0.0, unrealized(db, p) or 0.0) for p in open_positions(db, acct.id))


def real_day_pl_usd(db: Session, user_id: uuid.UUID, day_start: datetime) -> float:
    rows = db.scalars(select(TradePosition).where(TradePosition.user_id == user_id, TradePosition.money == "real",
                                                  (TradePosition.closed_at >= day_start) | TradePosition.status.in_(("open", "closing"))))
    total = 0.0
    for p in rows:
        if p.status == "closed":
            total += p.pnl or 0.0
        else:
            total += min(0.0, unrealized(db, p) or 0.0)
    return total


def peak_equity(db: Session, acct: ConnectedAccount, now: datetime) -> float | None:
    """Highest equity saved for this account in the last 90 days (portfolio snapshots)."""
    from app.models import PortfolioSnapshot
    return db.scalar(select(func.max(PortfolioSnapshot.equity)).where(
        PortfolioSnapshot.account_id == acct.id, PortfolioSnapshot.taken_at >= now - timedelta(days=90)))


def losing_streak(db: Session, acct: ConnectedAccount, st: UserSettings, now: datetime) -> tuple[int, float]:
    """(losses in a row among MarketMind's latest closed trades on this account, hours left of the pause)."""
    rows = db.execute(select(TradePosition.pnl, TradePosition.closed_at).where(
        TradePosition.account_id == acct.id, TradePosition.status == "closed").order_by(
        TradePosition.closed_at.desc()).limit(max(1, st.max_losing_streak))).all()
    n = 0
    for pnl, _ in rows:
        if pnl is not None and pnl < 0:
            n += 1
        else:
            break
    left = 0.0
    if n >= st.max_losing_streak and rows and rows[0][1]:
        left = max(0.0, (rows[0][1] + timedelta(hours=st.losing_streak_pause_hours) - now).total_seconds() / 3600)
    return n, left


def open_risk(db: Session, acct: ConnectedAccount) -> float:
    return sum(p.risk_amount or 0.0 for p in open_positions(db, acct.id))


# ------------------------------------------------------------------ the safety check

def _key(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:64]


def evaluate(db: Session, user: User, acct: ConnectedAccount, symbol: str, side: str, stop: float, target: float,
             risk_pct: float | None, automatic: bool = False, ignore_proposal: uuid.UUID | None = None,
             now: datetime | None = None) -> tuple[dict, dict]:
    """Collects the facts and runs the risk engine. Returns (result, quote)."""
    now = now or utcnow()
    st = settings_of(db, user)
    m = UNIVERSE_BY_SYMBOL.get(symbol)
    if not m:
        raise TradingError("Unknown market.")
    side = side.lower()
    if side not in ("buy", "sell"):
        raise TradingError("Side must be buy or sell.")
    money = markets.money_kind(acct.provider, acct.environment)
    if acct.provider in markets.CRYPTO_EXCHANGES and (not acct.last_sync_at or now - acct.last_sync_at > CRYPTO_FRESH) \
            and acct.status == "connected":
        try:  # a fresh balance before any exchange trade
            brokers.sync(db, acct, force=True)
            db.commit()
        except brokers.ConnectError:
            pass
    q = prices.fresh_quote(db, symbol, now)
    price = q.get("price")
    state = account_state(db, acct, now)
    allowed, why = markets.can_trade(acct.provider, symbol, side)
    normal = C.default_costs(symbol)
    if acct.provider in markets.CRYPTO_EXCHANGES:
        normal = {**normal, "fee_pct": 0.2}  # exchange taker fee ~0.1% each way (Coinbase's 0.8% is only for paper)
    rtc = normal["spread_pct"] + normal["fee_pct"] + 2 * normal["slippage_pct"]
    ms = C.min_size(symbol)
    rate = _usd_rate(db, symbol, price) if price else None
    day_start, week_start = period_starts(st, now)
    open_pos = open_positions(db, acct.id)
    dup = db.scalar(select(func.count()).select_from(TradeProposal).where(
        TradeProposal.account_id == acct.id, TradeProposal.symbol == symbol, TradeProposal.side == side,
        TradeProposal.status == "waiting", TradeProposal.expires_at > now,
        *( [TradeProposal.id != ignore_proposal] if ignore_proposal else [] ))) or 0
    evs, ev_problem = events_soon(db, m, now)
    watcher = watcher_status(db, user.id, now)
    sizing = "lots" if acct.provider == "mt5" else "units"
    streak = losing_streak(db, acct, st, now)
    min_units = ms["value"] if ms["kind"] == "units" else 0.0
    min_money = ms["value"] if ms["kind"] == "money" else 0.0
    if acct.provider in markets.CRYPTO_EXCHANGES:
        min_money = 6.0  # exchanges' smallest spot order is about 5 USDT; a little room for the fee
    inp = RiskInput(
        symbol=symbol, asset_class=m["asset_class"], side=side, entry=float(price or 0), stop=float(stop), target=float(target),
        risk_pct=float(risk_pct if risk_pct is not None else st.risk_per_trade_pct), round_trip_cost_pct=rtc,
        provider=acct.provider, money=money, access_mode=acct.access_mode,
        live_unlocked=acct.live_unlocked_at is not None and (money != "real" or real_money_allowed(db, user)),
        account_connected=state["connected"], account_data_fresh=state["fresh"], currency=state["currency"],
        equity=state["equity"], spendable=state["spendable"], quote_to_usd=rate or 1.0,
        market_allowed=allowed and (rate is not None or not price), market_reason=why or ("" if rate or not price else
                                                                                         "No exchange rate to US dollars for this market right now."),
        sizing=sizing, min_units=min_units, min_money=min_money, mode=st.operating_mode, max_risk_pct=st.risk_per_trade_pct,
        daily_loss_limit_pct=st.daily_loss_limit_pct, weekly_loss_limit_pct=st.weekly_loss_limit_pct,
        max_positions=st.max_positions, leverage_enabled=st.leverage_enabled, live_max_risk_usd=st.live_max_risk_usd,
        live_daily_loss_usd=st.live_daily_loss_usd, emergency_stop=st.emergency_stop,
        quote_age_minutes=q.get("age_minutes") if price else None,
        quote_problem=None if price else (q.get("problem") or "No live price."),
        market_open=bool(q.get("market_open", True)), day_pl=pl_since(db, acct, day_start), week_pl=pl_since(db, acct, week_start),
        real_day_pl_usd=real_day_pl_usd(db, user.id, day_start), open_positions=len(open_pos),
        same_market_open=any(p.symbol == symbol for p in open_pos), duplicate_waiting=dup > 0, events_soon=evs,
        watcher_online=watcher["online"], watcher_needed=money == "real" or (automatic and money == "demo"),
        max_drawdown_pct=st.max_drawdown_pct, peak_equity=peak_equity(db, acct, now), max_losing_streak=st.max_losing_streak,
        losing_streak=streak[0], streak_pause_left_hours=streak[1], max_open_risk_pct=st.max_open_risk_pct,
        open_risk_money=open_risk(db, acct),
    )
    result = check(inp)
    if ev_problem:
        result["notes"].append(ev_problem)
    result["price"] = {"price": price, "age_minutes": q.get("age_minutes"), "source": q.get("source"),
                       "market_open": q.get("market_open")}
    result["money"] = money
    result["costs_pct"] = round(rtc, 4)
    result["usd_rate"] = rate
    return result, q


# ------------------------------------------------------------------ ideas (proposals)

def proposal_view(p: TradeProposal, acct: ConnectedAccount | None = None) -> dict:
    m = UNIVERSE_BY_SYMBOL.get(p.symbol, {})
    return {"id": str(p.id), "account_id": str(p.account_id), "account": acct.label if acct else None,
            "money": markets.money_kind(acct.provider, acct.environment) if acct else None,
            "symbol": p.symbol, "market": m.get("name", p.symbol), "side": p.side, "entry_price": p.entry_price,
            "stop_loss": p.stop_loss, "take_profit": p.take_profit, "risk_pct": p.risk_pct, "risk_amount": p.risk_amount,
            "quantity": p.quantity, "currency": p.currency, "source": p.source, "reason": p.reason, "status": p.status,
            "checks": p.risk_check.get("checks", []), "failed": p.risk_check.get("failed", []), "notes": p.risk_check.get("notes", []),
            "reward_risk": (p.risk_check.get("size") or {}).get("reward_risk"),
            "created_at": p.created_at.isoformat(), "expires_at": p.expires_at.isoformat(),
            "decided_at": p.decided_at.isoformat() if p.decided_at else None, "decided_by": p.decided_by}


def create_proposal(db: Session, user: User, *, account_id, symbol: str, side: str, stop_loss: float, take_profit: float,
                    source: str, reason: str = "", risk_pct: float | None = None, activation_id: uuid.UUID | None = None,
                    mind_activation_id: uuid.UUID | None = None, idempotency: str | None = None,
                    now: datetime | None = None) -> TradeProposal:
    """Saves an idea with its safety check. Status 'waiting' (passed, needs approval) or 'blocked'."""
    now = now or utcnow()
    if source not in PROPOSAL_LIFETIME:
        raise TradingError("Unknown idea source.")
    acct = account_of(db, user, account_id)
    key = idempotency or _key(user.id, acct.id, symbol, side, stop_loss, take_profit, source, now.strftime("%Y%m%d%H%M"))
    existing = db.scalar(select(TradeProposal).where(TradeProposal.idempotency_key == key))
    if existing:
        return existing
    waiting = db.scalar(select(func.count()).select_from(TradeProposal).where(
        TradeProposal.user_id == user.id, TradeProposal.status == "waiting", TradeProposal.expires_at > now)) or 0
    if waiting >= MAX_WAITING:
        raise TradingError(f"{waiting} ideas are already waiting. Approve or reject some first.", 429)
    result, q = evaluate(db, user, acct, symbol, side, stop_loss, take_profit, risk_pct, automatic=source in ("strategy", "mind"), now=now)
    price = q.get("price")
    shape_ok = bool(price) and ((side == "buy" and stop_loss < price < take_profit) or (side == "sell" and take_profit < price < stop_loss))
    entry_for_row = float(price) if shape_ok else None  # the row must keep stop and target on the right sides
    status = "waiting" if result["passed"] else "blocked"
    p = TradeProposal(user_id=user.id, account_id=acct.id, symbol=symbol, side=side.lower(),
                      entry_price=entry_for_row if entry_for_row is not None else _midpoint(side, stop_loss, take_profit),
                      stop_loss=float(stop_loss), take_profit=float(take_profit),
                      risk_pct=float(risk_pct if risk_pct is not None else settings_of(db, user).risk_per_trade_pct),
                      risk_amount=result["size"]["risk_amount"], quantity=result["size"]["units"], currency=result["size"]["currency"],
                      source=source, activation_id=activation_id, mind_activation_id=mind_activation_id, reason=(reason or "")[:2000], status=status, risk_check=result,
                      idempotency_key=key, created_at=now, expires_at=now + PROPOSAL_LIFETIME[source],
                      decided_at=now if status == "blocked" else None, decided_by="risk_engine" if status == "blocked" else None)
    db.add(p)
    db.flush()
    who = {"you": "You", "ai": "The AI Analyst", "strategy": "A strategy", "mind": "Market Mind"}[source]
    m = UNIVERSE_BY_SYMBOL[symbol]
    journal.write(db, user.id, "idea", f"{who} suggested: {side.upper()} {m['name']} on {acct.label}, stop {stop_loss:g}, "
                  f"target {take_profit:g}." + (f" Reason: {reason[:300]}" if reason else ""),
                  account_id=acct.id, proposal_id=p.id, money=result["money"], data={"source": source})
    if status == "blocked":
        journal.write(db, user.id, "blocked", "Blocked: " + "; ".join(
            c["detail"] for c in result["checks"] if not c["ok"])[:1500], account_id=acct.id, proposal_id=p.id, money=result["money"],
            data={"failed": result["failed"]})
    else:
        journal.write(db, user.id, "waiting", f"Passed all {len(result['checks'])} safety checks. Waiting for approval.",
                      account_id=acct.id, proposal_id=p.id, money=result["money"])
        if source != "you":
            db.add(Notification(user_id=user.id, kind="trade_idea", title=f"Trade idea: {side.upper()} {m['name']}",
                                body=f"{who} suggested a trade on {acct.label}. It passed the safety checks and needs your approval.",
                                link="/app/trading"))
    return p


def _midpoint(side: str, stop: float, target: float) -> float:
    return (float(stop) + float(target)) / 2


def reject(db: Session, user: User, p: TradeProposal, by: str = "you", why: str = "") -> None:
    if p.status != "waiting":
        raise TradingError("This idea is not waiting any more.", 409)
    p.status, p.decided_at, p.decided_by = ("expired" if by == "expired" else "rejected"), utcnow(), by
    journal.write(db, user.id, "expired" if by == "expired" else "rejected", why or (
        "You rejected the idea." if by == "you" else "Rejected by the emergency stop." if by == "emergency_stop" else "The idea expired."),
        account_id=p.account_id, proposal_id=p.id)


def approve(db: Session, user: User, p: TradeProposal, by: str = "you", now: datetime | None = None) -> TradePosition:
    """Checks again with a fresh price, then places the trade. 'by' is 'you' (a tap in the app) or
    'autonomous' (a passed strategy, paper/demo only)."""
    now = now or utcnow()
    if p.status != "waiting":
        raise TradingError("This idea is not waiting for approval.", 409)
    if p.expires_at <= now:
        reject(db, user, p, by="expired")
        raise TradingError("This idea has expired. Prices move, so make a new one.", 409)
    acct = account_of(db, user, p.account_id)
    money = markets.money_kind(acct.provider, acct.environment)
    st = settings_of(db, user)
    if by == "autonomous":
        if money == "real":
            raise TradingError("Real-money trades always need your tap.", 403)
        if st.operating_mode != "autonomous" or p.source not in ("strategy", "mind"):
            raise TradingError("Only a strategy or Market Mind in Fully Autonomous mode may approve its own idea.", 403)
    elif by != "you":
        raise TradingError("Not allowed.", 403)
    result, q = evaluate(db, user, acct, p.symbol, p.side, p.stop_loss, p.take_profit, p.risk_pct,
                         automatic=by == "autonomous", ignore_proposal=p.id, now=now)
    p.risk_check = {**result, "rechecked_at": now.isoformat()}
    if not result["passed"]:
        p.status, p.decided_at, p.decided_by = "blocked", now, "risk_engine"
        journal.write(db, user.id, "blocked", "Blocked at approval (checked again with a fresh price): " + "; ".join(
            c["detail"] for c in result["checks"] if not c["ok"])[:1500], account_id=acct.id, proposal_id=p.id, money=money)
        db.flush()
        raise TradingError("The safety checks failed when checked again: " + ", ".join(result["failed"]) + ".", 409)
    p.entry_price, p.risk_amount, p.quantity = q["price"], result["size"]["risk_amount"], result["size"]["units"]
    p.status, p.decided_at, p.decided_by = "approved", now, by
    journal.write(db, user.id, "approved", "You approved the trade." if by == "you" else
                  "Approved automatically (Fully Autonomous mode, " + ("paper" if money == "paper" else "demo") + " account).",
                  account_id=acct.id, proposal_id=p.id, money=money)
    pos = TradePosition(user_id=user.id, account_id=acct.id, proposal_id=p.id, money=money, provider=acct.provider,
                        symbol=p.symbol, broker_symbol=markets.broker_symbol(acct.provider, p.symbol), side=p.side,
                        quantity=p.quantity, stop_loss=p.stop_loss, take_profit=p.take_profit, risk_amount=p.risk_amount,
                        currency=p.currency, status="opening", broker_refs={"usd_rate": result.get("usd_rate") or 1.0})
    db.add(pos)
    db.flush()
    if acct.provider == "paper":
        _open_paper(db, user, p, pos, q, now)
    elif acct.provider in markets.CRYPTO_EXCHANGES:
        _open_crypto(db, user, acct, p, pos, now)
    elif acct.provider == "mt5":
        _queue_mt5(db, user, acct, p, pos, now)
    if p.signal_id and by == "you":  # approving a trade made from a signal counts as taking that signal
        from app.models import SignalResponse
        r = db.scalar(select(SignalResponse).where(SignalResponse.signal_id == p.signal_id, SignalResponse.user_id == user.id))
        if r is None:
            db.add(SignalResponse(signal_id=p.signal_id, user_id=user.id, action="took", size={"text": "Placed through MarketMind."}, at=now))
        else:
            r.action = "took"
    return pos


# ------------------------------------------------------------------ paper trading

def _paper_costs(symbol: str) -> dict:
    return C.default_costs(symbol)


def _open_paper(db: Session, user: User, p: TradeProposal, pos: TradePosition, q: dict, now: datetime) -> None:
    c = _paper_costs(p.symbol)
    entry = prices.fill_price(p.symbol, p.side, q, c["spread_pct"], c["slippage_pct"], opening=True)
    # the stop must still be on the right side after the fill
    if (p.side == "buy" and entry <= p.stop_loss) or (p.side == "sell" and entry >= p.stop_loss):
        pos.status = "failed"
        p.status = "failed"
        journal.write(db, user.id, "order_failed", "Not placed: the price already moved past the stop-loss.",
                      account_id=p.account_id, proposal_id=p.id, position_id=pos.id, money="paper")
        return
    rate = pos.broker_refs.get("usd_rate") or 1.0
    fee = entry * (p.quantity or 0) * rate * c["fee_pct"] / 200
    pos.entry_price, pos.last_price, pos.opened_at, pos.last_checked_at = entry, q["price"], now, now
    pos.status, pos.stop_confirmed, pos.costs = "open", True, round(fee, 4)
    p.status = "placed"
    m = UNIVERSE_BY_SYMBOL[p.symbol]
    journal.write(db, user.id, "opened", f"Paper trade opened: {p.side.upper()} {(p.quantity or 0):,.6g} {m['name']} at {entry:,.6g} "
                  f"(stop {p.stop_loss:g}, target {p.take_profit:g}). Pretend money only.",
                  account_id=p.account_id, proposal_id=p.id, position_id=pos.id, money="paper",
                  data={"fill": entry, "quote": q.get("price"), "fee": fee})
    _paper_snapshot(db, pos.account_id)


def _paper_snapshot(db: Session, account_id: uuid.UUID) -> None:
    """Writes the paper account's new balance and open trades, so Portfolio and Connections show them."""
    acct = db.get(ConnectedAccount, account_id)
    balance = _paper_balance(db, account_id)
    positions = []
    open_pl = 0.0
    for p in open_positions(db, account_id):
        u = unrealized(db, p) or 0.0
        open_pl += u
        positions.append({"symbol": p.symbol, "side": "long" if p.side == "buy" else "short", "quantity": p.quantity,
                          "entry_price": p.entry_price, "mark_price": p.last_price, "unrealized_pl": u, "leverage": None,
                          "stop_loss": p.stop_loss, "take_profit": p.take_profit, "wallet": "paper"})
    data = {"currency": "USD", "equity": round(balance + open_pl, 2), "available": round(balance, 2), "margin_used": 0.0,
            "unrealized_pl": round(open_pl, 2),
            "balances": [{"asset": "USD", "free": round(balance, 2), "locked": 0.0, "value": round(balance, 2), "wallet": "paper"}],
            "positions": positions, "open_orders": [], "trades": [], "sections_failed": []}
    s = brokers._store_snapshot(db, acct, data, "paper_trade")
    s.checks = {**(s.checks or {}), "balance": round(balance, 2), "positions_without_stop": [], "issues": [],
                "external_positions": 0, "made_by_marketmind": len(positions)}


def _paper_balance(db: Session, account_id: uuid.UUID) -> float:
    snap = brokers.latest_snapshot(db, account_id)
    if snap and snap.source == "paper_trade" and (snap.checks or {}).get("balance") is not None:
        return float(snap.checks["balance"])
    return float(snap.equity or 0.0) if snap else 0.0


def _close_paper(db: Session, user_id: uuid.UUID, pos: TradePosition, exit_mid: float | None, reason: str, now: datetime,
                 exact_exit: float | None = None, q: dict | None = None) -> None:
    c = _paper_costs(pos.symbol)
    if exact_exit is not None:  # stop or target level touched: you get that level minus slippage
        exit_price = exact_exit * (1 - c["slippage_pct"] / 100) if pos.side == "buy" else exact_exit * (1 + c["slippage_pct"] / 100)
    else:
        exit_price = prices.fill_price(pos.symbol, pos.side, q or {"price": exit_mid}, c["spread_pct"], c["slippage_pct"], opening=False)
    rate = pos.broker_refs.get("usd_rate") or 1.0
    fee = exit_price * (pos.quantity or 0) * rate * c["fee_pct"] / 200
    gross = (exit_price - pos.entry_price) * (pos.quantity or 0) * _direction(pos.side) * rate
    balance = _paper_balance(db, pos.account_id)
    pnl = gross - fee - (pos.costs or 0.0)  # both fees (opening and closing) come off the result
    pos.exit_price, pos.closed_at, pos.close_reason, pos.status = exit_price, now, reason, "closed"
    pos.pnl, pos.costs = round(pnl, 2), round((pos.costs or 0) + fee, 4)
    db.flush()
    _paper_snapshot_with_balance(db, pos.account_id, round(balance + pnl, 2))
    m = UNIVERSE_BY_SYMBOL[pos.symbol]
    journal.write(db, user_id, "closed", f"Paper trade closed ({_reason_text(reason)}): {m['name']} at {exit_price:,.6g}. "
                  f"Result {pnl:+,.2f} USD after costs. Pretend money only.", account_id=pos.account_id, proposal_id=pos.proposal_id,
                  position_id=pos.id, money="paper", data={"exit": exit_price, "pnl": pnl, "reason": reason})


def _paper_snapshot_with_balance(db: Session, account_id: uuid.UUID, balance: float) -> None:
    acct = db.get(ConnectedAccount, account_id)
    data = {"currency": "USD", "equity": balance, "available": balance, "margin_used": 0.0, "unrealized_pl": 0.0,
            "balances": [{"asset": "USD", "free": balance, "locked": 0.0, "value": balance, "wallet": "paper"}],
            "positions": [], "open_orders": [], "trades": [], "sections_failed": []}
    s = brokers._store_snapshot(db, acct, data, "paper_trade")
    s.checks = {**(s.checks or {}), "balance": balance, "positions_without_stop": [], "issues": [], "external_positions": 0}
    db.flush()
    if open_positions(db, account_id):
        _paper_snapshot(db, account_id)


def _reason_text(reason: str) -> str:
    return {"stop_loss": "stop-loss hit", "take_profit": "target reached", "you": "you closed it",
            "emergency_stop": "emergency stop", "no_stop": "stop-loss could not be confirmed", "stopped_at_broker": "stop-loss hit at the broker",
            "closed_outside": "closed outside MarketMind"}.get(reason, reason)


def check_paper_position(db: Session, pos: TradePosition, now: datetime | None = None) -> str:
    """Looks at the 5-minute candles since the last check. If both the stop and the target were touched in the
    same candle, the stop counts (the careful assumption). A gap past the stop fills at the worse open price."""
    now = now or utcnow()
    since = max(pos.last_checked_at or pos.opened_at, pos.opened_at)
    try:
        candles = prices.candles_since(db, pos.symbol, since)
    except Exception as e:
        return f"skipped ({type(e).__name__})"
    long = pos.side == "buy"
    for c in candles:
        if c["t"] < pos.opened_at:  # this candle started before the trade: its high/low may be from earlier
            continue
        o, h, lo = c["open"], c["high"], c["low"]
        if long:
            if o <= pos.stop_loss:
                _close_paper(db, pos.user_id, pos, None, "stop_loss", now, exact_exit=o)
                return "closed"
            if lo <= pos.stop_loss:
                _close_paper(db, pos.user_id, pos, None, "stop_loss", now, exact_exit=pos.stop_loss)
                return "closed"
            if o >= pos.take_profit:
                _close_paper(db, pos.user_id, pos, None, "take_profit", now, exact_exit=o)
                return "closed"
            if h >= pos.take_profit:
                _close_paper(db, pos.user_id, pos, None, "take_profit", now, exact_exit=pos.take_profit)
                return "closed"
        else:
            if o >= pos.stop_loss:
                _close_paper(db, pos.user_id, pos, None, "stop_loss", now, exact_exit=o)
                return "closed"
            if h >= pos.stop_loss:
                _close_paper(db, pos.user_id, pos, None, "stop_loss", now, exact_exit=pos.stop_loss)
                return "closed"
            if o <= pos.take_profit:
                _close_paper(db, pos.user_id, pos, None, "take_profit", now, exact_exit=o)
                return "closed"
            if lo <= pos.take_profit:
                _close_paper(db, pos.user_id, pos, None, "take_profit", now, exact_exit=pos.take_profit)
                return "closed"
    if candles:
        pos.last_price = candles[-1]["close"]
        # check from the start of the newest candle next time (it may still be forming)
        pos.last_checked_at = max(candles[-1]["t"], pos.opened_at)
    return "open"


# ------------------------------------------------------------------ crypto exchanges (through the Frankfurt gateway)

def _sealed(db: Session, acct: ConnectedAccount) -> str:
    cred = db.get(EncryptedCredential, acct.id)
    if not cred:
        raise TradingError("This account has no saved API key.")
    return cred.sealed


def _open_crypto(db: Session, user: User, acct: ConnectedAccount, p: TradeProposal, pos: TradePosition, now: datetime) -> None:
    money = pos.money
    notional = round((p.quantity or 0) * p.entry_price, 2)
    req = {"action": "open_protected", "symbol": pos.broker_symbol, "quote_amount": notional, "stop_price": p.stop_loss,
           "client_id": "mm" + pos.id.hex[:20]}
    order = TradeOrder(user_id=user.id, account_id=acct.id, position_id=pos.id, action="open", status="picked", request=req, picked_at=now)
    db.add(order)
    journal.write(db, user.id, "order_sent", f"Buy order sent to {acct.label}: about {notional:,.2f} USDT of {pos.broker_symbol}, "
                  f"then a stop-loss at {p.stop_loss:g}.", account_id=acct.id, proposal_id=p.id, position_id=pos.id, money=money)
    db.flush()
    try:
        ans = gateway.trade(acct.provider, acct.environment, _sealed(db, acct), req)
        if ans.get("unknown_result"):
            raise gateway.GatewayUnavailable(ans.get("message") or "Lost contact with the exchange.")
    except gateway.GatewayUnavailable as e:
        # Unknown result: we don't know whether the buy happened. Mark for checking; never retry blindly.
        order.status, order.result = "failed", {"error": "gateway_unreachable", "message": str(e)}
        pos.status, p.status = "failed", "failed"
        pos.broker_refs = {**pos.broker_refs, "unknown_result": True}
        journal.write(db, user.id, "order_failed", f"The gateway couldn't be reached ({e}). The order may or may not have reached "
                      f"{acct.label}. Check the account; MarketMind will not retry.", account_id=acct.id, proposal_id=p.id,
                      position_id=pos.id, money=money)
        _alert(db, user.id, "Check your exchange account", f"MarketMind lost contact while sending a buy order to {acct.label}. "
               "Open the exchange and check whether a trade happened.")
        return
    order.result, order.done_at = _safe_answer(ans), utcnow()
    if not ans.get("ok") and not ans.get("filled_qty"):
        order.status, pos.status, p.status = "failed", "failed", "failed"
        journal.write(db, user.id, "order_failed", f"{acct.label} refused the order: {ans.get('message', 'no reason given')}",
                      account_id=acct.id, proposal_id=p.id, position_id=pos.id, money=money)
        return
    order.status = "done"
    pos.quantity = ans.get("net_qty") or ans.get("filled_qty")
    pos.entry_price = ans.get("avg_price") or p.entry_price
    pos.costs = ans.get("fee_quote") or 0.0
    pos.opened_at, pos.last_price, pos.last_checked_at = now, pos.entry_price, now
    pos.broker_refs = {**pos.broker_refs, "order_id": ans.get("order_id"), "stop_order_id": ans.get("stop_order_id")}
    p.status = "placed"
    journal.write(db, user.id, "opened", f"Bought {pos.quantity:,.8g} {pos.broker_symbol} at {pos.entry_price:,.6g} on {acct.label}.",
                  account_id=acct.id, proposal_id=p.id, position_id=pos.id, money=money, data=order.result)
    if ans.get("stop_confirmed"):
        pos.status, pos.stop_confirmed = "open", True
        journal.write(db, user.id, "stop_confirmed", f"Stop-loss at {p.stop_loss:g} is in place at {acct.label} (checked after the buy).",
                      account_id=acct.id, proposal_id=p.id, position_id=pos.id, money=money)
    else:
        sold = ans.get("closed_again")
        pos.status = "closed" if sold else "open"
        if sold:
            pos.closed_at, pos.close_reason = now, "no_stop"
            pos.exit_price = ans.get("close_avg_price")
            if pos.exit_price and pos.entry_price and pos.quantity:
                pos.pnl = round((pos.exit_price - pos.entry_price) * pos.quantity - (pos.costs or 0) - (ans.get("close_fee_quote") or 0), 4)
        journal.write(db, user.id, "stop_missing", (f"The stop-loss could not be placed at {acct.label}, so MarketMind sold again at once."
                                                    if sold else f"The stop-loss could not be placed at {acct.label} and the sell-back "
                                                    "also failed. Close this trade on the exchange now."),
                      account_id=acct.id, proposal_id=p.id, position_id=pos.id, money=money, data=order.result)
        if not sold:
            _alert(db, user.id, "Trade without a stop-loss", f"A {pos.broker_symbol} buy on {acct.label} has no stop-loss. Close it on the exchange now.")


def _safe_answer(ans: dict) -> dict:
    keep = ("ok", "error", "message", "order_id", "filled_qty", "net_qty", "avg_price", "fee_quote", "stop_order_id",
            "stop_confirmed", "closed_again", "close_avg_price", "close_fee_quote", "stop_status", "sold_qty", "price", "free_base")
    return {k: ans.get(k) for k in keep if k in ans}


def _alert(db: Session, user_id: uuid.UUID, title: str, body: str) -> None:
    db.add(Notification(user_id=user_id, kind="trading_alert", title=title[:200], body=body, link="/app/trading"))


def _close_crypto(db: Session, user_id: uuid.UUID, acct: ConnectedAccount, pos: TradePosition, reason: str, now: datetime) -> None:
    req = {"action": "close", "symbol": pos.broker_symbol, "quantity": pos.quantity,
           "stop_order_id": (pos.broker_refs or {}).get("stop_order_id"), "client_id": "mx" + pos.id.hex[:20]}
    order = TradeOrder(user_id=user_id, account_id=acct.id, position_id=pos.id, action="close", status="picked", request=req, picked_at=now)
    db.add(order)
    pos.status = "closing"
    try:
        ans = gateway.trade(acct.provider, acct.environment, _sealed(db, acct), req)
    except gateway.GatewayUnavailable as e:
        order.status, order.result = "failed", {"error": "gateway_unreachable", "message": str(e)}
        pos.status = "open"
        journal.write(db, user_id, "order_failed", f"Couldn't reach the gateway to close {pos.broker_symbol} ({e}). The stop-loss "
                      "is still at the exchange. MarketMind will try again on the next check.", account_id=acct.id,
                      position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
        return
    order.result, order.done_at = _safe_answer(ans), utcnow()
    if not ans.get("ok"):
        order.status, pos.status = "failed", "open"
        journal.write(db, user_id, "order_failed", f"{acct.label} didn't close the trade: {ans.get('message', 'no reason')}",
                      account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
        return
    order.status = "done"
    _mark_closed(db, user_id, pos, ans.get("avg_price"), reason, now, extra_fee=ans.get("fee_quote") or 0.0)


def _mark_closed(db: Session, user_id: uuid.UUID, pos: TradePosition, exit_price: float | None, reason: str, now: datetime,
                 extra_fee: float = 0.0, pnl: float | None = None) -> None:
    pos.status, pos.closed_at, pos.close_reason = "closed", now, reason
    pos.exit_price = exit_price
    pos.costs = round((pos.costs or 0.0) + extra_fee, 6)
    if pnl is not None:
        pos.pnl = round(pnl, 2)
    elif exit_price and pos.entry_price and pos.quantity:
        rate = (pos.broker_refs or {}).get("usd_rate") or 1.0
        pos.pnl = round((exit_price - pos.entry_price) * pos.quantity * _direction(pos.side) * rate - (pos.costs or 0.0), 2)
    m = UNIVERSE_BY_SYMBOL.get(pos.symbol, {"name": pos.symbol})
    journal.write(db, user_id, "closed", f"Trade closed ({_reason_text(reason)}): {m['name']}"
                  + (f" at {exit_price:,.6g}" if exit_price else "") + (f". Result {pos.pnl:+,.2f} {pos.currency}." if pos.pnl is not None else "."),
                  account_id=pos.account_id, proposal_id=pos.proposal_id, position_id=pos.id, money=pos.money,
                  data={"exit": exit_price, "pnl": pos.pnl, "reason": reason})


def check_crypto_position(db: Session, pos: TradePosition, now: datetime | None = None) -> str:
    """Is the stop still at the exchange, did it fill, and has the target been reached?"""
    now = now or utcnow()
    acct = db.get(ConnectedAccount, pos.account_id)
    try:
        ans = gateway.trade(acct.provider, acct.environment, _sealed(db, acct),
                            {"action": "status", "symbol": pos.broker_symbol, "stop_order_id": (pos.broker_refs or {}).get("stop_order_id")})
    except (gateway.GatewayUnavailable, TradingError) as e:
        return f"skipped ({e})"
    pos.last_checked_at = now
    if ans.get("price"):
        pos.last_price = ans["price"]
    status = ans.get("stop_status")
    if status == "filled":
        _mark_closed(db, pos.user_id, pos, ans.get("fill_price") or pos.stop_loss, "stopped_at_broker", now, extra_fee=ans.get("fee_quote") or 0.0)
        return "closed"
    if status in ("cancelled", "missing"):
        free = ans.get("free_base") or 0.0
        if free < (pos.quantity or 0) * 0.5:  # the coins are gone: closed outside MarketMind
            _mark_closed(db, pos.user_id, pos, ans.get("price"), "closed_outside", now)
            return "closed"
        pos.stop_confirmed = False
        journal.write(db, pos.user_id, "stop_missing", f"The stop-loss for {pos.broker_symbol} is no longer at the exchange. "
                      "MarketMind is selling to keep you safe.", account_id=pos.account_id, position_id=pos.id, money=pos.money)
        _close_crypto(db, pos.user_id, acct, pos, "no_stop", now)
        return "closed"
    if pos.last_price and pos.last_price >= pos.take_profit:
        _close_crypto(db, pos.user_id, acct, pos, "take_profit", now)
        return "closed" if pos.status == "closed" else "open"
    return "open"


# ------------------------------------------------------------------ MT5 (the connector on the user's PC)

def _queue_mt5(db: Session, user: User, acct: ConnectedAccount, p: TradeProposal, pos: TradePosition, now: datetime) -> None:
    rate = pos.broker_refs.get("usd_rate") or 1.0
    req = {"symbol": pos.broker_symbol, "side": p.side, "stop_loss": p.stop_loss, "take_profit": p.take_profit,
           "risk_amount": p.risk_amount, "currency": p.currency, "reference_price": p.entry_price,
           "max_price_move_pct": 0.3, "comment": "MM " + pos.id.hex[:8], "money": pos.money, "usd_rate": rate}
    db.add(TradeOrder(user_id=user.id, account_id=acct.id, position_id=pos.id, action="open", status="queued", request=req, created_at=now))
    p.status = "placed"
    journal.write(db, user.id, "order_sent", f"Order queued for the MT5 connector on your PC: {p.side.upper()} {pos.broker_symbol}, "
                  f"stop {p.stop_loss:g}, target {p.take_profit:g}, risking up to {p.risk_amount:,.2f} {p.currency}. "
                  "It is sent within about a minute if the connector is running and trading is allowed in it.",
                  account_id=acct.id, proposal_id=p.id, position_id=pos.id, money=pos.money)


def mt5_pending(db: Session, acct: ConnectedAccount, now: datetime | None = None) -> list[dict]:
    """Orders for the connector to carry out. Each one is handed out once ('picked')."""
    now = now or utcnow()
    st = db.get(UserSettings, acct.user_id)
    rows = list(db.scalars(select(TradeOrder).where(TradeOrder.account_id == acct.id, TradeOrder.status == "queued")
                           .order_by(TradeOrder.created_at)))
    out = []
    for o in rows:
        pos = db.get(TradePosition, o.position_id)
        if o.action == "open" and (st and st.emergency_stop):
            o.status, o.done_at, o.result = "cancelled", now, {"message": "Emergency stop is on."}
            pos.status = "failed"
            journal.write(db, acct.user_id, "order_failed", "Order cancelled before it was sent: the emergency stop is on.",
                          account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
            continue
        if o.action == "open" and now - o.created_at > MT5_PICKUP_LIMIT:
            o.status, o.done_at, o.result = "cancelled", now, {"message": "Not picked up within 10 minutes."}
            pos.status = "failed"
            journal.write(db, acct.user_id, "order_failed", "Order cancelled: the MT5 connector didn't pick it up within 10 minutes, "
                          "so the price may have moved.", account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
            continue
        o.status, o.picked_at = "picked", now
        req = dict(o.request)
        if o.action == "close":
            req = {"ticket": (pos.broker_refs or {}).get("ticket"), "symbol": pos.broker_symbol, "comment": "MM close " + pos.id.hex[:8]}
        out.append({"id": str(o.id), "action": o.action, **req})
    return out


def mt5_result(db: Session, acct: ConnectedAccount, order_id: str, r: dict, now: datetime | None = None) -> dict:
    now = now or utcnow()
    try:
        oid = uuid.UUID(order_id)
    except ValueError:
        return {"ok": False, "message": "Unknown order."}
    o = db.scalar(select(TradeOrder).where(TradeOrder.id == oid, TradeOrder.account_id == acct.id))
    if not o or o.status not in ("picked",):
        return {"ok": False, "message": "This order isn't waiting for a result."}
    pos = db.get(TradePosition, o.position_id)
    o.result, o.done_at = r, now
    uid = acct.user_id
    if o.action == "open":
        if not r.get("ok"):
            o.status, pos.status = "failed", "failed"
            journal.write(db, uid, "order_failed", "MT5 didn't place the order: " + str(r.get("message") or "no reason")[:400],
                          account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money, data=r)
            return {"ok": True}
        o.status = "done"
        pos.quantity, pos.entry_price, pos.opened_at = r.get("volume"), r.get("price"), now
        pos.last_price, pos.last_checked_at = r.get("price"), now
        pos.broker_symbol = (r.get("symbol") or pos.broker_symbol)[:40]
        pos.broker_refs = {**pos.broker_refs, "ticket": r.get("ticket"), "lots": r.get("volume")}
        journal.write(db, uid, "opened", f"MT5 filled {pos.side.upper()} {r.get('volume')} lot {pos.broker_symbol} at {r.get('price')}.",
                      account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money, data=r)
        if r.get("stop_confirmed"):
            pos.status, pos.stop_confirmed = "open", True
            if r.get("stop_loss"):
                pos.stop_loss = float(r["stop_loss"])
            journal.write(db, uid, "stop_confirmed", f"Stop-loss at {pos.stop_loss:g} confirmed on the MT5 position (ticket {r.get('ticket')}).",
                          account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
        elif r.get("closed_again"):
            _mark_closed(db, uid, pos, r.get("close_price"), "no_stop", now, pnl=r.get("close_profit"))
            journal.write(db, uid, "stop_missing", "MT5 didn't keep the stop-loss, so the connector closed the trade at once.",
                          account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
        else:
            pos.status = "open"
            journal.write(db, uid, "stop_missing", "The MT5 position has NO stop-loss and couldn't be closed. Close it in MT5 now.",
                          account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
            _alert(db, uid, "MT5 trade without a stop-loss", f"Close the {pos.broker_symbol} trade in MetaTrader 5 now.")
        return {"ok": True}
    # close
    if not r.get("ok"):
        o.status = "failed"
        pos.status = "open"
        journal.write(db, uid, "order_failed", "MT5 didn't close the trade: " + str(r.get("message") or "no reason")[:400],
                      account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
        return {"ok": True}
    o.status = "done"
    _mark_closed(db, uid, pos, r.get("price"), (pos.broker_refs or {}).get("close_reason") or "you", now, pnl=r.get("profit"))
    return {"ok": True}


def mt5_reconcile(db: Session, acct: ConnectedAccount, positions: list[dict], deals: list[dict], now: datetime | None = None) -> None:
    """After each connector update: an open MarketMind trade whose ticket is gone from MT5 was closed at the
    broker (stop-loss, target, or by hand). Its result comes from MT5's own deal history."""
    now = now or utcnow()
    tickets = {str(p.get("ticket")): p for p in positions}
    for pos in open_positions(db, acct.id):
        t = str((pos.broker_refs or {}).get("ticket") or "")
        if not t or pos.status == "opening":
            continue
        if t in tickets:
            live = tickets[t]
            pos.last_price = live.get("price_current") or pos.last_price
            pos.broker_refs = {**pos.broker_refs, "profit": round((live.get("profit") or 0) + (live.get("swap") or 0), 2)}
            pos.last_checked_at = now
            if not live.get("sl"):
                pos.stop_confirmed = False
            continue
        closing = [d for d in deals if str(d.get("position_id") or "") == t and d.get("entry") in (1, 2, 3)]
        profit = sum((d.get("profit") or 0) + (d.get("swap") or 0) + (d.get("commission") or 0) + (d.get("fee") or 0) for d in closing) if closing else None
        price = closing[-1].get("price") if closing else None
        reason = "stopped_at_broker"
        if price and pos.take_profit and abs(price - pos.take_profit) <= abs(pos.take_profit - (pos.entry_price or pos.take_profit)) * 0.1:
            reason = "take_profit"
        if pos.status == "closing":
            reason = (pos.broker_refs or {}).get("close_reason") or "you"
        _mark_closed(db, acct.user_id, pos, price, reason, now, pnl=profit)


# ------------------------------------------------------------------ closing and emergency stop

def close_position(db: Session, user: User, pos: TradePosition, reason: str = "you", now: datetime | None = None) -> None:
    now = now or utcnow()
    if pos.status not in ("open",):
        raise TradingError("This trade isn't open.", 409)
    acct = account_of(db, user, pos.account_id)
    if acct.provider == "paper":
        q = prices.fresh_quote(db, pos.symbol, now)
        if not q.get("price"):
            raise TradingError("No live price right now, so the paper trade can't be closed fairly. Try again in a minute.", 503)
        _close_paper(db, user.id, pos, q["price"], reason, now, q=q)
    elif acct.provider in markets.CRYPTO_EXCHANGES:
        journal.write(db, user.id, "close_requested", f"Closing {pos.broker_symbol} on {acct.label} ({_reason_text(reason)}).",
                      account_id=acct.id, position_id=pos.id, proposal_id=pos.proposal_id, money=pos.money)
        _close_crypto(db, user.id, acct, pos, reason, now)
    elif acct.provider == "mt5":
        pos.status = "closing"
        pos.broker_refs = {**pos.broker_refs, "close_reason": reason}
        db.add(TradeOrder(user_id=user.id, account_id=acct.id, position_id=pos.id, action="close", status="queued", request={}, created_at=now))
        journal.write(db, user.id, "close_requested", f"Close queued for the MT5 connector: {pos.broker_symbol} ({_reason_text(reason)}). "
                      "The stop-loss stays at the broker until it's closed.", account_id=acct.id, position_id=pos.id,
                      proposal_id=pos.proposal_id, money=pos.money)


def set_emergency(db: Session, user: User, on: bool, close_all: bool = False, reason: str = "", now: datetime | None = None) -> dict:
    now = now or utcnow()
    st = settings_of(db, user)
    closed, failed = 0, []
    if on:
        st.emergency_stop, st.emergency_at, st.emergency_reason = True, now, (reason or "You pressed the emergency stop.")[:300]
        for p in db.scalars(select(TradeProposal).where(TradeProposal.user_id == user.id, TradeProposal.status == "waiting")):
            reject(db, user, p, by="emergency_stop")
        for o in db.scalars(select(TradeOrder).where(TradeOrder.user_id == user.id, TradeOrder.status == "queued", TradeOrder.action == "open")):
            o.status, o.done_at, o.result = "cancelled", now, {"message": "Emergency stop."}
            pos = db.get(TradePosition, o.position_id)
            pos.status = "failed"
        journal.write(db, user.id, "emergency_on", "Emergency stop switched ON: no new trades can start" +
                      (", and MarketMind is closing its open trades." if close_all else ". Open trades keep their stop-losses."))
        if close_all:
            for pos in list(db.scalars(select(TradePosition).where(TradePosition.user_id == user.id, TradePosition.status == "open"))):
                try:
                    close_position(db, user, pos, "emergency_stop", now)
                    closed += 1
                except TradingError as e:
                    failed.append(f"{pos.symbol}: {e.message}")
    else:
        st.emergency_stop, st.emergency_reason, st.emergency_at = False, None, None
        journal.write(db, user.id, "emergency_off", "Emergency stop switched off. Trades can start again after the safety checks.")
    return {"emergency_stop": st.emergency_stop, "closing": closed, "problems": failed}


# ------------------------------------------------------------------ switching trading on per account

def set_account_trading(db: Session, user: User, acct: ConnectedAccount, on: bool) -> None:
    """Demo accounts only. Real money goes through the unlock checklist."""
    if acct.provider == "paper":
        raise TradingError("Paper accounts can always paper trade.")
    if on:
        if acct.environment != "demo":
            raise TradingError("Real-money accounts are unlocked with the checklist on the Trading page.")
        if acct.status != "connected":
            raise TradingError("Connect the account first.")
        if not (acct.permissions or {}).get("trade"):
            raise TradingError("This account's key (or MT5 terminal) doesn't allow trading. "
                               + ("Make a new key with spot trading on (never withdrawals)." if acct.provider in markets.CRYPTO_EXCHANGES
                                  else "Turn on Algo Trading in MetaTrader 5 and allow trading in the connector."))
        acct.access_mode = "demo_trading"
        journal.write(db, user.id, "trading_on", f"Demo trading switched on for {acct.label}.", account_id=acct.id, money="demo")
    else:
        for pos in open_positions(db, acct.id):
            if pos.status == "opening":
                raise TradingError("An order is on its way. Try again in a minute.", 409)
        acct.access_mode, acct.live_unlocked_at = "read_only", None
        journal.write(db, user.id, "trading_off", f"Trading switched off for {acct.label}. Open trades keep their stop-losses.",
                      account_id=acct.id)


def real_money_allowed(db: Session, user: User) -> bool:
    from app.core.platform import real_money_allowed as allowed
    return allowed(db, user)


def live_checklist(db: Session, user: User, acct: ConnectedAccount, now: datetime | None = None) -> list[dict]:
    now = now or utcnow()
    st = settings_of(db, user)
    finished = db.scalar(select(func.count()).select_from(TradePosition).where(
        TradePosition.user_id == user.id, TradePosition.money.in_(("paper", "demo")), TradePosition.status == "closed")) or 0
    same_demo = db.scalar(select(func.count()).select_from(TradePosition).where(
        TradePosition.user_id == user.id, TradePosition.money == "demo", TradePosition.provider == acct.provider,
        TradePosition.status == "closed", TradePosition.stop_confirmed.is_(True))) or 0
    w = watcher_status(db, user.id, now)
    snap = _latest(db, acct)
    cur = (snap.currency if snap else acct.base_currency) or ""
    items = [
        ("real_account", "This is a real-money account", acct.environment == "live"),
        ("connected", "Account connected and recently updated", acct.status == "connected" and account_state(db, acct, now)["fresh"]),
        ("trade_permission", "Trading allowed (never withdrawals)", bool((acct.permissions or {}).get("trade")) and
         not (acct.permissions or {}).get("withdraw")),
        ("usd", "Account is in US dollars (USD or USDT)", cur.upper() in ("USD", "USDT", "USDC")),
        ("practice", f"At least {LIVE_UNLOCK_MIN_TRADES} finished paper or demo trades ({finished} so far)",
         finished >= LIVE_UNLOCK_MIN_TRADES),
        ("demo_same_broker", f"At least 1 finished demo trade on {acct.provider.upper()} with its stop-loss confirmed ({same_demo} so far)",
         same_demo >= 1),
        ("watcher", "Safety watcher (MT5 connector) online on your PC", w["online"]),
        ("caps", f"Small caps set: ${st.live_max_risk_usd:g} a trade, ${st.live_daily_loss_usd:g} a day", True),
        ("emergency_off", "Emergency stop is off", not st.emergency_stop),
    ]
    if not real_money_allowed(db, user):
        items.insert(0, ("owner_allows", "The owner allows real money for your account", False))
    return [{"key": k, "label": label, "ok": bool(ok)} for k, label, ok in items]


def unlock_live(db: Session, user: User, acct: ConnectedAccount, password: str, typed: str, now: datetime | None = None) -> None:
    now = now or utcnow()
    if not verify_password(password or "", user.password_hash):
        raise TradingError("Your password is not correct.", 403)
    if (typed or "").strip().lower() != LIVE_CONFIRM_TEXT.lower():
        raise TradingError(f'Type exactly: "{LIVE_CONFIRM_TEXT}".', 422)
    items = live_checklist(db, user, acct, now)
    missing = [i["label"] for i in items if not i["ok"]]
    if missing:
        raise TradingError("Not yet: " + "; ".join(missing) + ".", 409)
    acct.access_mode, acct.live_unlocked_at = "live_trading", now
    journal.write(db, user.id, "live_unlocked", f"Real-money trading unlocked for {acct.label}. Every real trade still needs your tap, "
                  "and the real-money caps apply.", account_id=acct.id, money="real")


# ------------------------------------------------------------------ views

def position_view(db: Session, pos: TradePosition, acct: ConnectedAccount | None = None) -> dict:
    m = UNIVERSE_BY_SYMBOL.get(pos.symbol, {})
    return {"id": str(pos.id), "proposal_id": str(pos.proposal_id), "account_id": str(pos.account_id),
            "account": acct.label if acct else None, "money": pos.money, "provider": pos.provider, "symbol": pos.symbol,
            "market": m.get("name", pos.symbol), "broker_symbol": pos.broker_symbol, "side": pos.side, "quantity": pos.quantity,
            "lots": (pos.broker_refs or {}).get("lots"), "entry_price": pos.entry_price, "stop_loss": pos.stop_loss,
            "take_profit": pos.take_profit, "risk_amount": pos.risk_amount, "currency": pos.currency, "status": pos.status,
            "stop_confirmed": pos.stop_confirmed, "opened_at": pos.opened_at.isoformat() if pos.opened_at else None,
            "closed_at": pos.closed_at.isoformat() if pos.closed_at else None, "exit_price": pos.exit_price,
            "close_reason": pos.close_reason, "close_reason_text": _reason_text(pos.close_reason) if pos.close_reason else None,
            "pnl": pos.pnl, "costs": pos.costs, "last_price": pos.last_price, "open_pl": unrealized(db, pos),
            "last_checked_at": pos.last_checked_at.isoformat() if pos.last_checked_at else None}
