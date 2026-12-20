"""Switching trading on for an account. Demo trading needs a broker that allows trading.
Real money needs every check below to pass, plus the user's password and a typed confirmation."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import verify_password
from app.models import ConnectedAccount, TradePosition, User
from app.risk import engine
from app.trading import journal
from app.trading.service import TradingError, key_can_trade, settings_of, utcnow

MIN_PRACTICE_TRADES = 5
CONFIRM_PHRASE = "I accept real-money risk"


def practice_trades(db: Session, user_id) -> int:
    db.flush()
    return db.scalar(select(func.count()).select_from(TradePosition).join(ConnectedAccount, ConnectedAccount.id == TradePosition.account_id)
                     .where(TradePosition.user_id == user_id, TradePosition.status == "closed", TradePosition.stop_verified.is_(True),
                            ConnectedAccount.environment == "demo", TradePosition.close_reason != "paper reset")) or 0


def live_checklist(db: Session, user: User, acct: ConnectedAccount) -> dict:
    st = settings_of(db, user.id)
    items = []

    def add(key, label, ok, detail):
        items.append({"key": key, "label": label, "passed": bool(ok), "detail": detail})

    add("real_account", "This is a real-money account", acct.environment == "live" and acct.provider != "paper",
        "Yes." if acct.environment == "live" else "Demo and paper accounts can't be switched to real money.")
    add("connected", "Connected and up to date", acct.status == "connected" and acct.last_sync_at is not None
        and utcnow() - acct.last_sync_at < timedelta(minutes=10), "Last update within 10 minutes." if acct.last_sync_at else "Never synced.")
    p = acct.permissions or {}
    add("permissions", "Broker allows trading, never withdrawals", key_can_trade(acct),
        "Trading allowed, withdrawals off." if key_can_trade(acct) else
        ("This key can't trade: make a new key with trading on (withdrawals off)." if acct.provider != "mt5"
         else "Algo trading is switched off in your MT5 terminal."))
    tests = engine.self_test()
    bad = [t["case"] for t in tests if not t["passed"]]
    add("self_test", f"Risk engine safety tests ({len(tests)})", not bad, "All passed." if not bad else "Failed: " + ", ".join(bad))
    n = practice_trades(db, user.id)
    add("practice", f"At least {MIN_PRACTICE_TRADES} finished paper or demo trades", n >= MIN_PRACTICE_TRADES, f"{n} finished so far.")
    ok = st.watchdog_seen_at is not None and (utcnow() - st.watchdog_seen_at).total_seconds() <= engine.MAX_WATCHDOG_AGE_S
    add("watchdog", "Safety watcher on your PC is online", ok, "Checked in recently." if ok else "Start the MT5 connector on your PC.")
    add("mode", "Mode is Approval-Based or Fully Autonomous", st.operating_mode in ("approval", "autonomous"),
        f"Current mode: {st.operating_mode}.")
    add("caps", "Small real-money caps are set", st.live_max_risk_usd <= 10 and st.live_daily_loss_usd <= 25,
        f"Max ${st.live_max_risk_usd:g} at risk per trade, max ${st.live_daily_loss_usd:g} loss a day.")
    add("not_stopped", "Emergency stop is off", not st.trading_paused, st.paused_reason or "Trading is on.")
    return {"ready": all(i["passed"] for i in items), "items": items, "confirm_phrase": CONFIRM_PHRASE}


def set_mode(db: Session, user: User, acct: ConnectedAccount, mode: str, password: str | None = None, phrase: str | None = None) -> None:
    if acct.provider == "paper":
        raise TradingError("The paper account is always in paper mode.")
    if mode == "read_only":
        old = acct.access_mode
        acct.access_mode = "read_only"
        journal.write(db, user.id, "trading_off", f"Trading switched off for {acct.label} (was {old}).", acct.id)
        return
    if mode == "demo_trading":
        if acct.environment != "demo":
            raise TradingError("Demo trading is only for demo accounts.")
        if acct.status != "connected" or not key_can_trade(acct):
            raise TradingError("This account isn't connected with trading allowed yet. For exchanges, add a key with trading "
                               "switched on (withdrawals off). For MT5, allow algo trading in the terminal.")
        acct.access_mode = "demo_trading"
        journal.write(db, user.id, "trading_on", f"Demo trading switched on for {acct.label}.", acct.id)
        return
    if mode == "live_trading":
        chk = live_checklist(db, user, acct)
        if not chk["ready"]:
            raise TradingError("Not every check has passed yet: " + ", ".join(i["label"] for i in chk["items"] if not i["passed"]) + ".")
        if (phrase or "").strip() != CONFIRM_PHRASE:
            raise TradingError(f'Type exactly: {CONFIRM_PHRASE}')
        if not verify_password(password or "", user.password_hash):
            raise TradingError("Password is not correct.", 403)
        acct.access_mode = "live_trading"
        journal.write(db, user.id, "live_on", f"REAL-MONEY trading switched on for {acct.label}, with caps of "
                      f"${settings_of(db, user.id).live_max_risk_usd:g} per trade and ${settings_of(db, user.id).live_daily_loss_usd:g} a day.", acct.id)
        return
    raise TradingError("Unknown mode.")
