"""The trade checker: the regular round that keeps trades safe and up to date.

It runs when (a) the free outside pinger (cron-job.org) calls /api/cron/trading-tick, (b) the MT5 connector
on the user's PC sends its update (about every minute), (c) the Trading page is open, or (d) the daily
Vercel schedule fires. Each round is short and safe to repeat:
1. old ideas expire;
2. open paper trades are checked against 5-minute candles (crypto every 5 min, others every 15 min to stay
   inside the free data limit);
3. open exchange trades: is the stop-loss still at the exchange, did it fill, was the target reached;
4. switched-on strategies, and markets Market Mind is watching, are checked when a new candle has closed;
5. the safety watcher: if the MT5 connector stops checking in while real money is switched on, the user is told.
Plain code only. The AI is never involved."""
from __future__ import annotations

import time as _time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.market.universe import UNIVERSE_BY_SYMBOL
from app.models import (ConnectedAccount, MarketCache, MindActivation, Notification, StrategyActivation, TradePosition,
                        TradeProposal, User)
from app.trading import journal, markets, signals
from app.trading import service as T

LOCK_ID = 707_001
MIN_GAP = timedelta(seconds=50)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _due(pos: TradePosition, now: datetime) -> bool:
    m = UNIVERSE_BY_SYMBOL.get(pos.symbol, {})
    every = T.CHECK_EVERY["crypto" if m.get("asset_class") == "crypto" else "other"]
    return not pos.last_checked_at or now - pos.last_checked_at >= every


def _watcher_alerts(db: Session, user_ids: set[uuid.UUID], now: datetime) -> None:
    for uid in user_ids:
        live = db.scalar(select(ConnectedAccount.id).where(ConnectedAccount.user_id == uid, ConnectedAccount.access_mode == "live_trading").limit(1))
        if not live:
            continue
        w = T.watcher_status(db, uid, now)
        key = f"watcher:{uid}"
        row = db.get(MarketCache, ("trading", key))
        before = (row.payload or {}).get("online") if row else None
        if before is not None and before != w["online"]:
            msg = ("The MT5 connector on your PC stopped checking in, so real-money and automatic trading are paused. "
                   "Open trades keep their stop-losses at the broker." if not w["online"] else
                   "The MT5 connector on your PC is checking in again. Real-money trading can continue.")
            journal.write(db, uid, "watcher", msg)
            db.add(Notification(user_id=uid, kind="trading_alert", title="Safety watcher " + ("offline" if not w["online"] else "back online"),
                                body=msg, link="/app/trading"))
        if row:
            row.payload, row.fetched_at = {"online": w["online"]}, now
        else:
            db.add(MarketCache(kind="trading", key=key, payload={"online": w["online"]}, fetched_at=now))


def run(db: Session, user_id: uuid.UUID | None = None, seconds: float = 45.0, now: datetime | None = None) -> dict:
    """One round. With user_id: only that user's trades (used by the MT5 connector and the Trading page)."""
    now = now or utcnow()
    started = _time.monotonic()
    out = {"expired": 0, "checked": 0, "closed": 0, "strategies": 0, "mind": 0, "skipped": []}

    def time_left() -> bool:
        return _time.monotonic() - started < seconds

    scope = (lambda q, col: q.where(col == user_id)) if user_id else (lambda q, col: q)

    # 1. expire old ideas
    for p in db.scalars(scope(select(TradeProposal).where(TradeProposal.status == "waiting", TradeProposal.expires_at <= now),
                              TradeProposal.user_id)):
        user = db.get(User, p.user_id)
        T.reject(db, user, p, by="expired")
        out["expired"] += 1
    db.commit()

    # 2 + 3. open trades
    positions = list(db.scalars(scope(select(TradePosition).where(TradePosition.status == "open",
                                                                  TradePosition.provider.in_(("paper",) + markets.CRYPTO_EXCHANGES)),
                                      TradePosition.user_id).order_by(TradePosition.last_checked_at.asc().nullsfirst())))
    for pos in positions:
        if not time_left():
            out["skipped"].append("time")
            break
        if not _due(pos, now):
            continue
        try:
            if pos.provider == "paper":
                r = T.check_paper_position(db, pos, now)
            else:
                r = T.check_crypto_position(db, pos, now)
            out["checked"] += 1
            if r == "closed":
                out["closed"] += 1
            db.commit()
        except Exception as e:  # one broken check must never stop the others
            db.rollback()
            out["skipped"].append(f"{pos.symbol}: {type(e).__name__}")

    # 4. strategies
    # only people who may use MarketMind now (approved and not blocked) get new ideas; open trades above are still looked after
    allowed = select(User.id).where(User.is_active.is_(True), User.approved_at.is_not(None))
    for a in list(db.scalars(scope(select(StrategyActivation).where(StrategyActivation.active.is_(True),
                                                                    StrategyActivation.user_id.in_(allowed)), StrategyActivation.user_id))):
        if not time_left():
            out["skipped"].append("time")
            break
        try:
            r = signals.scan(db, a, now)
            if r not in ("not due",):
                out["strategies"] += 1
            db.commit()
        except Exception as e:
            db.rollback()
            out["skipped"].append(f"strategy {a.strategy_name[:30]}: {type(e).__name__}")

    # 4b. Market Mind
    from app.mind import live as mind_live
    for a in list(db.scalars(scope(select(MindActivation).where(MindActivation.active.is_(True), MindActivation.user_id.in_(allowed)),
                                   MindActivation.user_id))):
        if not time_left():
            out["skipped"].append("time")
            break
        try:
            r = mind_live.scan(db, a, now)
            if r not in ("not due",):
                out["mind"] += 1
            db.commit()
        except Exception as e:
            db.rollback()
            out["skipped"].append(f"market mind {a.symbol}: {type(e).__name__}")

    # 4c. signals for placing by hand (platform-wide; only in the public round)
    if not user_id and time_left():
        from app.signals import engine as signal_engine
        try:
            r = signal_engine.run(db, now, seconds=max(5.0, seconds - (_time.monotonic() - started)))
            out["signals"] = {k: r[k] for k in ("new", "closed", "checked")}
            out["skipped"] += r["skipped"]
        except Exception as e:
            db.rollback()
            out["skipped"].append(f"signals: {type(e).__name__}")

    # 5. watcher
    users = {user_id} if user_id else set(db.scalars(select(ConnectedAccount.user_id).where(ConnectedAccount.access_mode == "live_trading")))
    _watcher_alerts(db, users, now)
    db.commit()
    return out


def run_public(db: Session, seconds: float = 45.0) -> dict:
    """For the outside pinger. It needs no secret because it can't do anything the system wouldn't do on its own;
    it runs at most once every 50 seconds and only one at a time."""
    now = utcnow()
    got = db.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOCK_ID}).scalar()
    if not got:
        return {"ran": False, "why": "busy"}
    row = db.get(MarketCache, ("trading", "tick"))
    if row and now - row.fetched_at < MIN_GAP:
        return {"ran": False, "why": "too soon"}
    if row:
        row.fetched_at, row.payload = now, {"at": now.isoformat()}
    else:
        db.add(MarketCache(kind="trading", key="tick", payload={"at": now.isoformat()}, fetched_at=now))
    db.commit()
    return {"ran": True, **run(db, None, seconds, now)}
