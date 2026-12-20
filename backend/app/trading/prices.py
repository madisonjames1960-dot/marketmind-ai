"""Live prices for trading: a fresh price to check and fill a trade, and recent 5-minute candles to
see whether an open paper trade touched its stop-loss or target.

Uses the same free market-data sources as the rest of MarketMind (never a broker account; Rule 1).
Twelve Data (forex, gold, US shares/funds) costs 1 free credit per call, shared with the rest of the app
through the per-minute budget. Coinbase (crypto) is free."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from app.market import service as market
from app.market import sources
from app.market.sources import SourceError

FIVE_MIN = timedelta(minutes=5)
FILL_MAX_AGE = {"crypto": timedelta(seconds=60), "other": timedelta(minutes=3)}
HTTP_TRANSPORT = None  # tests replace the internet


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse(v) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _describe(m: dict, q: dict, now: datetime) -> dict:
    got = _parse(q.get("retrieved_at")) or now
    age = (now - got).total_seconds() / 60
    open_ = True
    if m["data_source"] == "twelvedata" and q.get("is_market_open") is False:
        open_ = False
    if m["data_source"] == "finnhub":
        last = _parse(q.get("data_time"))
        if not last or now - last > timedelta(minutes=30):
            open_ = False
        age = max(age, (now - last).total_seconds() / 60) if last else age
    if m["asset_class"] == "forex" or m["symbol"] == "XAUUSD":
        wd, hr = now.weekday(), now.hour
        if wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22):
            open_ = False
    return {"price": q.get("price"), "bid": q.get("bid"), "ask": q.get("ask"), "age_minutes": round(age, 2),
            "market_open": open_, "source": q.get("source"), "problem": q.get("stale_reason") if q.get("stale") else None}


def fresh_quote(db: Session, symbol: str, now: datetime | None = None) -> dict:
    """A price no older than the fill limit (fetches a new one when needed). Never raises:
    problems come back in 'problem' so the risk engine can block with a clear reason."""
    now = now or utcnow()
    m = market.UNIVERSE_BY_SYMBOL[symbol]
    if not m.get("data_source"):
        return {"price": None, "problem": "No live price source for this market.", "age_minutes": None, "market_open": False}
    limit = FILL_MAX_AGE["crypto" if m["asset_class"] == "crypto" else "other"]
    cached = market._cache_get(db, "quote", symbol, limit)
    if cached and cached.get("price"):
        return _describe(m, cached, now)
    try:
        if m["data_source"] == "twelvedata" and market.take_twelve_credits(db, 1) < 1:
            raise SourceError("The free price limit for this minute is used up. Try again in a minute.")
        q = market._fetch_quote(m)
    except SourceError as e:
        old = market._cache_get(db, "quote", symbol, None)
        if old and old.get("price"):
            d = _describe(m, old, now)
            d["problem"] = f"Couldn't get a new price ({e})."
            return d
        return {"price": None, "problem": f"Couldn't get a price ({e}).", "age_minutes": None, "market_open": True}
    market._cache_put(db, "quote", symbol, q)
    db.commit()
    return _describe(m, q, now)


def fill_price(symbol: str, side: str, q: dict, spread_pct: float, slippage_pct: float, opening: bool) -> float:
    """The price a paper trade gets: the real bid/ask when the source has them, otherwise the mid price
    moved by half the usual spread. Slippage always makes it a little worse."""
    buying = (side == "buy") == opening
    price = q["price"]
    if buying and q.get("ask"):
        base = q["ask"]
    elif not buying and q.get("bid"):
        base = q["bid"]
    else:
        base = price * (1 + spread_pct / 200) if buying else price * (1 - spread_pct / 200)
    return base * (1 + slippage_pct / 100) if buying else base * (1 - slippage_pct / 100)


def candles_since(db: Session, symbol: str, since: datetime) -> list[dict]:
    """5-minute candles from 'since' until now (the newest may still be forming; its high and low
    are real prices that already happened). Oldest first."""
    m = market.UNIVERSE_BY_SYMBOL[symbol]
    now = utcnow()
    since = max(since, now - timedelta(hours=24))
    if m["data_source"] == "coinbase":
        with sources._client(HTTP_TRANSPORT) as c:
            try:
                r = c.get(f"{sources.COINBASE}/{m['data_symbol']}/candles",
                          params={"granularity": 300, "start": (since - FIVE_MIN).isoformat(), "end": now.isoformat()})
                r.raise_for_status()
            except httpx.HTTPError as e:
                raise SourceError(f"Coinbase candles unavailable ({type(e).__name__}).") from e
        rows = r.json() if isinstance(r.json(), list) else []
        out = [{"t": datetime.fromtimestamp(x[0], timezone.utc), "low": float(x[1]), "high": float(x[2]),
                "open": float(x[3]), "close": float(x[4])} for x in rows if isinstance(x, list) and len(x) >= 5]
    else:
        if market.take_twelve_credits(db, 1) < 1:
            raise SourceError("The free price limit for this minute is used up.")
        need = int((now - since).total_seconds() // 300) + 3
        data_symbol = m["data_symbol"]
        with sources._client(HTTP_TRANSPORT) as c:
            try:
                r = c.get(f"{sources.TWELVE}/time_series", params={"symbol": data_symbol, "interval": "5min", "timezone": "UTC",
                                                                   "outputsize": min(max(need, 3), 300), "apikey": sources._twelve_key()})
                sources._twelve_http(r)
            except httpx.HTTPError as e:
                raise SourceError(f"Twelve Data candles unavailable ({type(e).__name__}).") from e
        data = r.json()
        sources._twelve_error(data)
        out = []
        for v in data.get("values") or []:
            t = _parse(str(v.get("datetime", "")).replace(" ", "T"))
            if t:
                out.append({"t": t, "open": float(v["open"]), "high": float(v["high"]), "low": float(v["low"]), "close": float(v["close"])})
    return sorted((c for c in out if c["t"] + FIVE_MIN > since), key=lambda c: c["t"])
