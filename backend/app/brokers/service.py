"""Broker connections: creating accounts, saving sealed keys, syncing, and reconciliation.

Rules that hold everywhere in this file:
- The broker is the source of truth. We copy what it reports; we never "correct" it.
- Keys are sealed before they touch the database and are never logged or shown again.
- A key that can withdraw money is refused and not stored.
- Nothing here can place, change or cancel an order. Accounts are 'read_only' or 'paper'."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.brokers import gateway, vault
from app.core.config import get_settings
from app.models import BrokerTrade, ConnectedAccount, ConnectorToken, EncryptedCredential, PortfolioSnapshot

CRYPTO = ("binance", "bybit", "okx")
PROVIDER_NAMES = {"paper": "Paper account", "binance": "Binance", "bybit": "Bybit", "okx": "OKX", "mt5": "MetaTrader 5"}
MAX_ACCOUNTS = 12
MIN_SYNC_GAP = timedelta(seconds=60)
MIN_PUSH_GAP = timedelta(seconds=20)
STALE_AFTER = {"mt5": timedelta(minutes=10), "paper": None, "binance": timedelta(minutes=30),
               "bybit": timedelta(minutes=30), "okx": timedelta(minutes=30)}
USD_LIKE = {"USD", "USDT", "USDC", "FDUSD"}


class ConnectError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def mask(ref) -> str | None:
    s = str(ref or "").strip()
    return ("••••" + s[-4:]) if s else None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------ creating accounts

def create_account(db: Session, user_id: uuid.UUID, provider: str, label: str, environment: str) -> tuple[ConnectedAccount, str | None]:
    """Returns (account, one-time connector token for MT5 or None)."""
    count = db.query(ConnectedAccount).filter(ConnectedAccount.user_id == user_id).count()
    if count >= MAX_ACCOUNTS:
        raise ConnectError(f"You can connect up to {MAX_ACCOUNTS} accounts.")
    if provider == "paper":
        environment = "demo"
    acct = ConnectedAccount(user_id=user_id, provider=provider, label=label.strip()[:80] or PROVIDER_NAMES[provider],
                            environment=environment, access_mode="paper" if provider == "paper" else "read_only",
                            status="awaiting_credentials" if provider in CRYPTO else "awaiting_connector",
                            capabilities={"read": True, "place_orders": False})
    db.add(acct)
    db.flush()
    token = None
    if provider == "paper":
        start = get_settings().paper_start_balance
        acct.status, acct.base_currency, acct.account_ref_masked = "connected", "USD", "PAPER"
        acct.permissions = {"read": True, "trade": True, "withdraw": False}
        acct.capabilities = {"read": True, "place_orders": True, "paper_cash": start}
        _store_snapshot(db, acct, _paper_data(start), "paper")
    elif provider == "mt5":
        token = new_connector_token(db, acct)
    return acct, token


def _paper_data(balance: float) -> dict:
    return {"currency": "USD", "equity": balance, "available": balance, "margin_used": 0.0, "unrealized_pl": 0.0,
            "balances": [{"asset": "USD", "free": balance, "locked": 0.0, "value": balance, "wallet": "paper"}],
            "positions": [], "open_orders": [], "trades": [], "sections_failed": [], "permissions": {}}


def reset_paper(db: Session, acct: ConnectedAccount, balance: float) -> None:
    if acct.provider != "paper":
        raise ConnectError("Only paper accounts can be reset.")
    from app.models import TradePosition
    for p in db.query(TradePosition).filter(TradePosition.account_id == acct.id, TradePosition.status != "closed"):
        p.status, p.closed_at, p.close_reason, p.pnl, p.exit_price = "closed", utcnow(), "paper reset", 0.0, p.entry_price
    db.query(BrokerTrade).filter(BrokerTrade.account_id == acct.id).delete()
    acct.capabilities = {**(acct.capabilities or {}), "paper_cash": balance}
    _store_snapshot(db, acct, _paper_data(balance), "paper_reset")


def new_connector_token(db: Session, acct: ConnectedAccount) -> str:
    now = utcnow()
    for t in db.scalars(select(ConnectorToken).where(ConnectorToken.account_id == acct.id, ConnectorToken.revoked_at.is_(None))):
        t.revoked_at = now
    token = "mmc_" + secrets.token_urlsafe(32)
    db.add(ConnectorToken(account_id=acct.id, token_hash=token_hash(token)))
    return token


# ------------------------------------------------------------------ API keys (crypto exchanges)

def save_credentials(db: Session, acct: ConnectedAccount, api_key: str, api_secret: str, passphrase: str | None) -> dict:
    """Seal the key, test it through the gateway, and keep it only if the test passes."""
    if acct.provider not in CRYPTO:
        raise ConnectError("This account type does not use API keys.")
    api_key, api_secret = api_key.strip(), api_secret.strip()
    passphrase = (passphrase or "").strip() or None
    if acct.provider == "okx" and not passphrase:
        raise ConnectError("OKX keys need the passphrase you chose when creating the key.")
    try:
        sealed = vault.seal(api_key, api_secret, passphrase)
        answer = gateway.read_account(acct.provider, acct.environment, sealed)
    except (vault.VaultNotReady, gateway.GatewayUnavailable) as e:
        raise ConnectError(str(e), 503) from None
    finally:
        api_secret = passphrase = None  # noqa: F841 — drop the plain secret as soon as possible
    if not answer.get("ok"):
        acct.last_error = answer.get("message", "The key was not accepted.")[:500]
        if answer.get("error") == "withdraw_enabled":
            acct.status = "error"
            acct.permissions = answer.get("permissions") or {}
        return {"ok": False, "error": answer.get("error"), "message": acct.last_error}
    db.merge(EncryptedCredential(account_id=acct.id, sealed=sealed, key_id=vault.key_id(), api_key_hint="…" + api_key[-4:]))
    _apply(db, acct, answer["data"], "gateway")
    return {"ok": True, "warnings": key_warnings(acct)}


def key_warnings(acct: ConnectedAccount) -> list[str]:
    if acct.provider not in CRYPTO:  # MT5 has no API key; the connector itself can only read
        return []
    p = acct.permissions or {}
    w = []
    if p.get("trade"):
        w.append("This key can place trades. MarketMind will only READ with it until live trading is built (Phase 7) and you "
                 "switch it on yourself. A read-only key is safer for now.")
    if p.get("transfer"):
        w.append("This key can move money between your own exchange wallets. It cannot withdraw, but read-only is safer.")
    if acct.environment == "live" and p.get("ip_restricted") is False and p.get("trade"):
        w.append("The key is not limited to an IP address. Keep it read-only.")
    return w


# ------------------------------------------------------------------ syncing

def sync(db: Session, acct: ConnectedAccount, force: bool = False) -> dict:
    if acct.status == "disabled":
        raise ConnectError("This account is paused. Turn it back on first.")
    if acct.provider == "paper":
        return {"ok": True, "message": "Paper accounts are always up to date."}
    if acct.provider == "mt5":
        return {"ok": True, "message": "MetaTrader 5 updates arrive from the connector on your PC about every minute."}
    if not force and acct.last_sync_at and utcnow() - acct.last_sync_at < MIN_SYNC_GAP:
        return {"ok": True, "message": "Already up to date (synced less than a minute ago)."}
    cred = db.get(EncryptedCredential, acct.id)
    if not cred:
        raise ConnectError("Add your API key first.")
    try:
        answer = gateway.read_account(acct.provider, acct.environment, cred.sealed)
    except gateway.GatewayUnavailable as e:
        acct.last_error = str(e)
        return {"ok": False, "message": str(e)}
    if not answer.get("ok"):
        acct.status, acct.last_error = "error", answer.get("message", "Sync failed.")[:500]
        if answer.get("error") == "withdraw_enabled":
            db.delete(cred)  # someone added withdrawal permission at the exchange: drop the key at once
            acct.last_error = "Withdrawal was switched on for this key at the exchange, so MarketMind deleted it. " \
                              "Create a new key without withdrawals."
        return {"ok": False, "message": acct.last_error}
    _apply(db, acct, answer["data"], "gateway")
    from app.trading.service import reconcile_broker_positions
    reconcile_broker_positions(db, acct)
    return {"ok": True, "message": "Synced."}


def _apply(db: Session, acct: ConnectedAccount, data: dict, source: str) -> PortfolioSnapshot:
    acct.account_ref_masked = mask(data.get("account_ref")) or acct.account_ref_masked
    acct.base_currency = data.get("currency") or acct.base_currency
    if data.get("permissions"):
        acct.permissions = data["permissions"]
    acct.status, acct.last_error = "connected", None
    snap = _store_snapshot(db, acct, data, source)
    _store_trades(db, acct, data.get("trades") or [])
    return snap


def _store_snapshot(db: Session, acct: ConnectedAccount, data: dict, source: str) -> PortfolioSnapshot:
    prev = latest_snapshot(db, acct.id)
    snap = PortfolioSnapshot(account_id=acct.id, taken_at=utcnow(), currency=data.get("currency") or "USD",
                             equity=data.get("equity"), available=data.get("available"), margin_used=data.get("margin_used"),
                             unrealized_pl=data.get("unrealized_pl"), balances=data.get("balances") or [],
                             positions=data.get("positions") or [], open_orders=data.get("open_orders") or [],
                             checks=reconcile(prev, data), source=source)
    db.add(snap)
    acct.last_sync_at = snap.taken_at
    return snap


def _store_trades(db: Session, acct: ConnectedAccount, trades: list[dict]) -> int:
    rows = []
    for t in trades[:500]:
        when = _when(t.get("executed_at"))
        if not t.get("id") or not when:
            continue
        rows.append({"account_id": acct.id, "broker_trade_id": str(t["id"])[:80], "symbol": str(t.get("symbol") or "?")[:40],
                     "side": str(t.get("side") or "")[:10], "quantity": float(t.get("quantity") or 0), "price": float(t.get("price") or 0),
                     "fee": t.get("fee"), "fee_currency": t.get("fee_currency"), "realized_pl": t.get("realized_pl"),
                     "pl_currency": t.get("pl_currency"), "executed_at": when, "kind": t.get("kind") or "trade"})
    if rows:
        db.execute(pg_insert(BrokerTrade).values(rows).on_conflict_do_nothing(index_elements=["account_id", "broker_trade_id"]))
    return len(rows)


def _when(v) -> datetime | None:
    if isinstance(v, datetime):
        return v
    try:
        d = datetime.fromisoformat(str(v))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def latest_snapshot(db: Session, account_id: uuid.UUID) -> PortfolioSnapshot | None:
    db.flush()  # the session does not flush by itself: read what was just written
    return db.scalar(select(PortfolioSnapshot).where(PortfolioSnapshot.account_id == account_id)
                     .order_by(PortfolioSnapshot.taken_at.desc(), PortfolioSnapshot.id.desc()).limit(1))


# ------------------------------------------------------------------ reconciliation

def _pos_key(p: dict) -> str:
    return f"{p.get('symbol')}|{p.get('side')}|{p.get('ticket') or ''}"


def reconcile(prev: PortfolioSnapshot | None, data: dict) -> dict:
    """Compare what the broker says now with what it said last time. MarketMind placed none of these
    positions (it cannot trade in Phase 6), so every position is reported as 'opened outside MarketMind'."""
    positions = data.get("positions") or []
    now_keys = {_pos_key(p): p for p in positions}
    old_keys = {_pos_key(p): p for p in (prev.positions if prev else [])}
    issues = []
    no_stop = [p["symbol"] for p in positions if not p.get("stop_loss")]
    if no_stop:
        issues.append(f"{len(no_stop)} open position(s) have no stop-loss at the broker: {', '.join(sorted(set(no_stop))[:8])}.")
    for s in data.get("sections_failed") or []:
        issues.append(f"Could not read part of the account — {s}")
    if prev and prev.currency != (data.get("currency") or prev.currency):
        issues.append(f"Account currency changed from {prev.currency} to {data.get('currency')}.")
    return {
        "positions_without_stop": sorted(set(no_stop)),
        "opened": [now_keys[k]["symbol"] for k in now_keys.keys() - old_keys.keys()] if prev else [],
        "closed": [old_keys[k]["symbol"] for k in old_keys.keys() - now_keys.keys()] if prev else [],
        "external_positions": len(positions),
        "sections_failed": data.get("sections_failed") or [],
        "issues": issues,
        "source_of_truth": "broker",
    }


def freshness(acct: ConnectedAccount) -> dict:
    limit = STALE_AFTER.get(acct.provider)
    if not acct.last_sync_at:
        return {"stale": acct.provider != "paper", "age_minutes": None}
    age = utcnow() - acct.last_sync_at
    return {"stale": bool(limit and age > limit), "age_minutes": round(age.total_seconds() / 60, 1)}


# ------------------------------------------------------------------ MT5 connector push

def mt5_account_by_token(db: Session, token: str) -> ConnectedAccount | None:
    if not token or not token.startswith("mmc_"):
        return None
    t = db.scalar(select(ConnectorToken).where(ConnectorToken.token_hash == token_hash(token), ConnectorToken.revoked_at.is_(None)))
    if not t:
        return None
    t.last_used_at = utcnow()
    return db.get(ConnectedAccount, t.account_id)


def _ts(sec) -> str | None:
    try:
        return datetime.fromtimestamp(int(sec), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def mt5_push(db: Session, acct: ConnectedAccount, p: dict) -> dict:
    """p is already validated by the API layer (see router.MT5Push)."""
    if acct.status == "disabled":
        raise ConnectError("This account is paused in MarketMind.", 409)
    if acct.last_sync_at and utcnow() - acct.last_sync_at < MIN_PUSH_GAP:
        raise ConnectError("Too frequent. Send at most one update every 20 seconds.", 429)
    a = p["account"]
    is_demo = a["trade_mode"] != 2  # 0 demo, 1 contest, 2 real
    if (acct.environment == "demo") != is_demo:
        acct.status = "error"
        acct.last_error = (f"This connection is set up as {acct.environment.upper()}, but the MT5 terminal is logged into a "
                           f"{'DEMO' if is_demo else 'REAL'} account. Log into the right account or add a new connection.")
        return {"ok": False, "message": acct.last_error}
    positions = [{"symbol": x["symbol"], "ticket": str(x["ticket"]), "side": "long" if x["type"] == 0 else "short",
                  "quantity": x["volume"], "entry_price": x["price_open"], "mark_price": x["price_current"],
                  "unrealized_pl": round(x["profit"] + x.get("swap", 0.0), 2), "leverage": None,
                  "stop_loss": x["sl"] or None, "take_profit": x["tp"] or None, "wallet": "mt5"} for x in p["positions"]]
    orders = [{"id": str(o["ticket"]), "symbol": o["symbol"], "side": "buy" if o["type"] in (0, 2, 4, 6) else "sell",
               "type": MT5_ORDER_TYPES.get(o["type"], str(o["type"])), "quantity": o["volume"], "price": o["price_open"] or None,
               "stop_price": o.get("sl") or None, "created_at": _ts(o.get("time_setup")), "wallet": "mt5"} for o in p["orders"]]
    trades = []
    for d in p["deals"]:
        when = _ts(d["time"])
        if d["type"] == 2:  # balance operation: deposit / withdrawal — never counted as trading profit
            trades.append({"id": f"bal-{d['ticket']}", "symbol": "BALANCE", "side": "in" if d["profit"] >= 0 else "out",
                           "quantity": 0.0, "price": 0.0, "fee": None, "fee_currency": None, "realized_pl": None,
                           "pl_currency": None, "executed_at": when, "kind": "deposit" if d["profit"] >= 0 else "withdrawal"})
        elif d["type"] in (0, 1) and d["symbol"]:
            closing = d.get("entry") in (1, 2, 3)
            fee = (d.get("commission") or 0.0) + (d.get("fee") or 0.0)
            trades.append({"id": f"deal-{d['ticket']}-p{d.get('position_id') or 0}", "symbol": d["symbol"], "side": "buy" if d["type"] == 0 else "sell",
                           "quantity": d["volume"], "price": d["price"], "fee": round(-fee, 2) if fee else None,
                           "fee_currency": a["currency"],
                           "realized_pl": round(d["profit"] + (d.get("swap") or 0.0), 2) if closing else None,
                           "pl_currency": a["currency"] if closing else None, "executed_at": when, "kind": "trade"})
    data = {"account_ref": a["login"], "currency": a["currency"], "equity": a["equity"], "available": a["margin_free"],
            "margin_used": a["margin"], "unrealized_pl": a["profit"],
            "balances": [{"asset": a["currency"], "free": a["margin_free"], "locked": a["margin"], "value": a["equity"], "wallet": "mt5"}],
            "positions": positions, "open_orders": orders, "trades": trades, "sections_failed": [],
            "permissions": {"read": True, "trade": bool(a.get("trade_allowed")), "withdraw": False}}
    acct.capabilities = {**(acct.capabilities or {}), "server": a.get("server", "")[:60], "company": a.get("company", "")[:60],
                         "leverage": a.get("leverage"), "connector_version": p.get("connector_version")}
    _apply(db, acct, data, "mt5_connector")
    from app.trading.service import reconcile_broker_positions
    reconcile_broker_positions(db, acct)
    return {"ok": True}


MT5_ORDER_TYPES = {2: "buy_limit", 3: "sell_limit", 4: "buy_stop", 5: "sell_stop", 6: "buy_stop_limit", 7: "sell_stop_limit"}
