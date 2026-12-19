"""Gets market data with caching. Broker accounts are never used here (Rule 1)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.market import sources
from app.market.analytics import measure
from app.market.sources import RateLimited, SourceError, SourceNotConfigured
from sqlalchemy import text
from app.market.universe import UNIVERSE, UNIVERSE_BY_SYMBOL
from app.models import MarketCache

QUOTE_TTL = {"coinbase": timedelta(minutes=2), "finnhub": timedelta(minutes=5), "twelvedata": timedelta(minutes=15)}
DAILY_TTL = timedelta(hours=6)
TWELVE_BATCH = 7
TWELVE_PER_MINUTE = 8  # Twelve Data free plan: 8 credits per minute, 1 credit per symbol


def take_twelve_credits(db: Session, wanted: int) -> int:
    """No key → nothing to spend; the source itself reports "not configured".
    Shared per-minute budget across all server instances (stored in the database).
    Returns how many credits we may spend now (0..wanted)."""
    from app.core.config import get_settings
    if wanted <= 0:
        return 0
    if not get_settings().twelvedata_api_key:
        return wanted
    minute = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    used = db.execute(text(
        "INSERT INTO market_cache (kind, key, payload, fetched_at) VALUES ('budget', :k, jsonb_build_object('used', 0), now()) "
        "ON CONFLICT (kind, key) DO UPDATE SET fetched_at = now() RETURNING (payload->>'used')::int"), {"k": f"twelvedata:{minute}"}).scalar()
    grant = max(0, min(wanted, TWELVE_PER_MINUTE - (used or 0)))
    if grant:
        db.execute(text("UPDATE market_cache SET payload = jsonb_build_object('used', (payload->>'used')::int + :n) "
                        "WHERE kind='budget' AND key=:k"), {"n": grant, "k": f"twelvedata:{minute}"})
    db.commit()
    return grant


def _budget_or_raise(db: Session, m: dict) -> None:
    if m["data_source"] == "twelvedata" or m.get("history_source") == "twelvedata":
        if take_twelve_credits(db, 1) < 1:
            raise RateLimited("Free data limit for this minute is used up (Twelve Data: 8 per minute). Try again in a minute.")

# Tests replace this with a fake transport.
HTTP_TRANSPORT = None


def _cache_get(db: Session, kind: str, key: str, ttl: timedelta | None) -> dict | None:
    row = db.get(MarketCache, (kind, key))
    if not row:
        return None
    if ttl is not None and datetime.now(timezone.utc) - row.fetched_at > ttl:
        return None
    return row.payload


def _cache_put(db: Session, kind: str, key: str, payload: dict) -> None:
    stmt = insert(MarketCache).values(kind=kind, key=key, payload=payload, fetched_at=datetime.now(timezone.utc))
    db.execute(stmt.on_conflict_do_update(index_elements=["kind", "key"], set_={"payload": payload, "fetched_at": stmt.excluded.fetched_at}))


def _fetch_quote(m: dict) -> dict:
    if m["data_source"] == "coinbase":
        return sources.coinbase_quote(m["data_symbol"], HTTP_TRANSPORT)
    if m["data_source"] == "finnhub":
        return sources.finnhub_quote(m["data_symbol"], HTTP_TRANSPORT)
    if m["data_source"] == "twelvedata":
        got = sources.twelvedata_quotes([m["data_symbol"]], HTTP_TRANSPORT)
        if m["data_symbol"] not in got:
            raise SourceError(f"No Twelve Data quote for {m['symbol']}.")
        return got[m["data_symbol"]]
    raise SourceNotConfigured(m.get("notes") or "No free data source for this market yet.")


def get_quote(db: Session, symbol: str) -> dict:
    m = UNIVERSE_BY_SYMBOL[symbol]
    if m["data_source"]:
        cached = _cache_get(db, "quote", symbol, QUOTE_TTL[m["data_source"]])
        if cached:
            return {**cached, "from_cache": True}
    try:
        if m["data_source"] == "twelvedata":
            _budget_or_raise(db, m)
        q = _fetch_quote(m)
    except SourceError as e:
        old = _cache_get(db, "quote", symbol, None)
        if old and not isinstance(e, SourceNotConfigured):
            return {**old, "from_cache": True, "stale": True, "stale_reason": str(e)}
        raise
    _cache_put(db, "quote", symbol, q)
    db.commit()
    return {**q, "from_cache": False}


def get_quotes(db: Session, symbols: list[str]) -> dict[str, dict]:
    """Quotes for many markets. Fresh cache is used first; Twelve Data symbols are
    fetched in one small batch per call so we never burst past the free limit.
    Returns {symbol: quote | {"error": ...}}."""
    out: dict[str, dict] = {}
    need: list[dict] = []
    for s in symbols:
        m = UNIVERSE_BY_SYMBOL[s]
        if not m["data_source"]:
            out[s] = {"error": m.get("notes") or "No data source yet.", "unavailable": True}
            continue
        cached = _cache_get(db, "quote", s, QUOTE_TTL[m["data_source"]])
        if cached:
            out[s] = {**cached, "from_cache": True}
        else:
            need.append(m)

    twelve = [m for m in need if m["data_source"] == "twelvedata"]
    others = [m for m in need if m["data_source"] != "twelvedata"]

    if twelve:
        allowed = take_twelve_credits(db, min(len(twelve), TWELVE_BATCH))
        batch, later = twelve[:allowed], twelve[allowed:]
        try:
            if not batch:
                raise RateLimited("Free data limit for this minute is used up. These will load on the next refresh.")
            got = sources.twelvedata_quotes([m["data_symbol"] for m in batch], HTTP_TRANSPORT)
            for m in batch:
                if m["data_symbol"] in got:
                    _cache_put(db, "quote", m["symbol"], got[m["data_symbol"]])
                    out[m["symbol"]] = {**got[m["data_symbol"]], "from_cache": False}
                else:
                    out[m["symbol"]] = {"error": "No quote returned."}
        except SourceError as e:
            for m in (batch or later):
                out[m["symbol"]] = _stale_or_error(db, m["symbol"], str(e), isinstance(e, SourceNotConfigured), pending=isinstance(e, RateLimited))
            if not batch:
                later = []
        for m in later:
            out[m["symbol"]] = _stale_or_error(db, m["symbol"], "Waiting for the next refresh (free-plan limit).", False, pending=True)

    def one(m):
        try:
            return m["symbol"], _fetch_quote(m), None
        except SourceError as e:
            return m["symbol"], None, e

    with ThreadPoolExecutor(max_workers=6) as pool:
        for sym, q, err in pool.map(one, others):
            if q:
                _cache_put(db, "quote", sym, q)
                out[sym] = {**q, "from_cache": False}
            else:
                out[sym] = _stale_or_error(db, sym, str(err), isinstance(err, SourceNotConfigured))
    db.commit()
    return out


def _stale_or_error(db: Session, symbol: str, reason: str, not_configured: bool, pending: bool = False) -> dict:
    old = _cache_get(db, "quote", symbol, None)
    if old:
        return {**old, "from_cache": True, "stale": True, "stale_reason": reason}
    return {"error": reason, "not_configured": not_configured, "pending": pending}


def get_daily(db: Session, symbol: str) -> list[dict]:
    m = UNIVERSE_BY_SYMBOL[symbol]
    cached = _cache_get(db, "daily", symbol, DAILY_TTL)
    if cached:
        return cached["candles"]
    src = m.get("history_source")
    if src == "coinbase":
        candles = sources.coinbase_daily(m["data_symbol"], HTTP_TRANSPORT)
    elif src == "twelvedata":
        try:
            if take_twelve_credits(db, 1) < 1:
                raise RateLimited("Free data limit for this minute is used up (Twelve Data: 8 per minute). The chart will load in a minute.")
            candles = sources.twelvedata_daily(m["data_symbol"], HTTP_TRANSPORT)
        except SourceError:
            old = _cache_get(db, "daily", symbol, None)
            if old:
                return old["candles"]
            raise
    else:
        raise SourceNotConfigured(m.get("notes") or "No price history source for this market yet.")
    _cache_put(db, "daily", symbol, {"candles": candles, "source": src})
    db.commit()
    return candles


def get_measurements(db: Session, symbol: str) -> dict:
    m = UNIVERSE_BY_SYMBOL[symbol]
    candles = get_daily(db, symbol)
    source = "Coinbase Exchange" if m["history_source"] == "coinbase" else "Twelve Data"
    return {**measure(candles, m["asset_class"]), "history_source": source}


def universe_summary() -> list[dict]:
    return [{k: m[k] for k in ("symbol", "name", "asset_class", "sub_class", "venue", "data_source", "quote_currency",
                               "trading_hours", "tick_size", "lot_size", "min_order_size", "max_leverage", "margin_requirement",
                               "can_research", "can_trade", "trade_status", "notes")} for m in UNIVERSE]
