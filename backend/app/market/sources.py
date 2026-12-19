"""Market-data adapters. None of these touch a broker account (Rule 1).

Every adapter returns plain dicts with the time the data refers to
(`data_time`) and when we fetched it (`retrieved_at`), and raises
SourceError with a plain-language reason when data can't be fetched.
"""
from datetime import datetime, timezone

import httpx

from app.core.config import get_settings


class SourceError(Exception):
    pass


class SourceNotConfigured(SourceError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _f(v) -> float | None:
    try:
        return None if v in (None, "", "null") else float(v)
    except (TypeError, ValueError):
        return None


def _client(transport) -> httpx.Client:
    return httpx.Client(timeout=12, transport=transport, headers={"user-agent": "MarketMindAI/0.2"})


# ---------------------------------------------------------------- Coinbase

COINBASE = "https://api.exchange.coinbase.com/products"


def coinbase_quote(symbol: str, transport=None) -> dict:
    try:
        with _client(transport) as c:
            t = c.get(f"{COINBASE}/{symbol}/ticker")
            if t.status_code == 404:
                raise SourceError(f"{symbol} is not listed on Coinbase.")
            t.raise_for_status()
            s = c.get(f"{COINBASE}/{symbol}/stats")
            s.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"Coinbase data unavailable ({type(e).__name__}).") from e
    tk, st = t.json(), s.json()
    price, open_24h = _f(tk.get("price")), _f(st.get("open"))
    bid, ask = _f(tk.get("bid")), _f(tk.get("ask"))
    return {
        "price": price, "bid": bid, "ask": ask,
        "spread_pct": round((ask - bid) / price * 100, 4) if price and bid and ask else None,
        "change_pct": round((price - open_24h) / open_24h * 100, 2) if price and open_24h else None,
        "change_period": "24h", "high": _f(st.get("high")), "low": _f(st.get("low")),
        "volume": _f(st.get("volume")), "volume_unit": f"{symbol.split('-')[0]} traded on Coinbase (24h)",
        "data_time": tk.get("time"), "retrieved_at": now_iso(), "source": "Coinbase Exchange public data",
    }


def coinbase_daily(symbol: str, transport=None) -> list[dict]:
    """Up to 300 daily candles, oldest first."""
    try:
        with _client(transport) as c:
            r = c.get(f"{COINBASE}/{symbol}/candles", params={"granularity": 86400})
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"Coinbase history unavailable ({type(e).__name__}).") from e
    rows = r.json()
    if not isinstance(rows, list):
        raise SourceError("Coinbase returned no history.")
    candles = [{"time": datetime.fromtimestamp(row[0], timezone.utc).date().isoformat(), "low": _f(row[1]), "high": _f(row[2]),
                "open": _f(row[3]), "close": _f(row[4]), "volume": _f(row[5])} for row in rows if len(row) >= 6]
    return sorted(candles, key=lambda x: x["time"])


# -------------------------------------------------------------- Twelve Data

TWELVE = "https://api.twelvedata.com"


def _twelve_key() -> str:
    key = get_settings().twelvedata_api_key
    if not key:
        raise SourceNotConfigured("Forex, metals and stock history need TWELVEDATA_API_KEY (free). It is not added yet.")
    return key


def _twelve_error(data) -> None:
    if isinstance(data, dict) and data.get("status") == "error":
        code = data.get("code")
        if code == 429:
            raise RateLimited("Twelve Data free limit reached (8 requests per minute). Showing the last known data; try again in a minute.")
        raise SourceError(f"Twelve Data error: {str(data.get('message', 'unknown'))[:120]}")


class RateLimited(SourceError):
    pass


def _twelve_http(r: httpx.Response) -> None:
    if r.status_code == 429:
        raise RateLimited("Twelve Data free limit reached (8 requests per minute). Showing the last known data; try again in a minute.")
    if r.status_code in (401, 403):
        raise SourceError("Twelve Data rejected the key. Check TWELVEDATA_API_KEY.")
    if r.status_code >= 400:
        try:
            msg = r.json().get("message")
        except ValueError:
            msg = None
        raise SourceError(f"Twelve Data error {r.status_code}: {str(msg or 'request refused')[:160]}")


def _twelve_quote_row(q: dict) -> dict:
    close, prev = _f(q.get("close")), _f(q.get("previous_close"))
    return {
        "price": close, "bid": None, "ask": None, "spread_pct": None,
        "change_pct": _f(q.get("percent_change")) if q.get("percent_change") not in (None, "") else (
            round((close - prev) / prev * 100, 2) if close and prev else None),
        "change_period": "since previous daily close", "high": _f(q.get("high")), "low": _f(q.get("low")),
        "volume": _f(q.get("volume")), "volume_unit": "shares (exchange volume)" if q.get("volume") else None,
        "is_market_open": q.get("is_market_open"),
        "data_time": q.get("datetime"), "retrieved_at": now_iso(), "source": "Twelve Data",
    }


def twelvedata_quotes(data_symbols: list[str], transport=None) -> dict[str, dict]:
    """Batch quotes. Free plan = 8 credits per minute; one credit per symbol."""
    key = _twelve_key()
    try:
        with _client(transport) as c:
            r = c.get(f"{TWELVE}/quote", params={"symbol": ",".join(data_symbols), "apikey": key})
            _twelve_http(r)
    except httpx.HTTPError as e:
        raise SourceError(f"Twelve Data unavailable ({type(e).__name__}).") from e
    data = r.json()
    _twelve_error(data)
    if len(data_symbols) == 1:
        data = {data_symbols[0]: data}
    out = {}
    for sym in data_symbols:
        q = data.get(sym)
        if isinstance(q, dict) and q.get("status") != "error" and q.get("close") is not None:
            out[sym] = _twelve_quote_row(q)
    return out


def twelvedata_daily(data_symbol: str, transport=None, days: int = 200) -> list[dict]:
    key = _twelve_key()
    try:
        with _client(transport) as c:
            r = c.get(f"{TWELVE}/time_series", params={"symbol": data_symbol, "interval": "1day", "outputsize": days, "apikey": key})
            _twelve_http(r)
    except httpx.HTTPError as e:
        raise SourceError(f"Twelve Data history unavailable ({type(e).__name__}).") from e
    data = r.json()
    _twelve_error(data)
    values = data.get("values") or []
    candles = [{"time": v.get("datetime", "")[:10], "open": _f(v.get("open")), "high": _f(v.get("high")), "low": _f(v.get("low")),
                "close": _f(v.get("close")), "volume": _f(v.get("volume"))} for v in values]
    return sorted([c for c in candles if c["close"] is not None], key=lambda x: x["time"])


# ------------------------------------------------------------------ Finnhub

FINNHUB = "https://finnhub.io/api/v1"


def finnhub_key() -> str:
    key = get_settings().finnhub_api_key
    if not key:
        raise SourceNotConfigured("US stock quotes and news need FINNHUB_API_KEY (free). It is not added yet.")
    return key


def finnhub_quote(symbol: str, transport=None) -> dict:
    key = finnhub_key()
    try:
        with _client(transport) as c:
            r = c.get(f"{FINNHUB}/quote", params={"symbol": symbol, "token": key})
            if r.status_code == 429:
                raise SourceError("Finnhub free limit reached (60 per minute). Try again shortly.")
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"Finnhub unavailable ({type(e).__name__}).") from e
    q = r.json()
    if not q or not q.get("c"):
        raise SourceError(f"No Finnhub quote for {symbol}.")
    ts = q.get("t")
    return {
        "price": _f(q.get("c")), "bid": None, "ask": None, "spread_pct": None, "change_pct": _f(q.get("dp")),
        "change_period": "since previous daily close", "high": _f(q.get("h")), "low": _f(q.get("l")),
        "volume": None, "volume_unit": None,
        "data_time": datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None,
        "retrieved_at": now_iso(), "source": "Finnhub",
    }


# ------------------------------------------------------- Meme coins (on-chain)

def dexscreener_search(query: str, transport=None) -> list[dict]:
    """Public DexScreener data — no key."""
    try:
        with _client(transport) as c:
            r = c.get("https://api.dexscreener.com/latest/dex/search", params={"q": query})
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"DexScreener unavailable ({type(e).__name__}).") from e
    pairs = r.json().get("pairs") or []
    out = []
    for p in pairs[:25]:
        created = p.get("pairCreatedAt")
        out.append({
            "chain": p.get("chainId"), "dex": p.get("dexId"), "url": p.get("url"), "pair_address": p.get("pairAddress"),
            "token_address": (p.get("baseToken") or {}).get("address"), "symbol": (p.get("baseToken") or {}).get("symbol"),
            "name": (p.get("baseToken") or {}).get("name"), "quote_symbol": (p.get("quoteToken") or {}).get("symbol"),
            "price_usd": _f(p.get("priceUsd")), "liquidity_usd": _f((p.get("liquidity") or {}).get("usd")),
            "volume_24h_usd": _f((p.get("volume") or {}).get("h24")), "change_24h_pct": _f((p.get("priceChange") or {}).get("h24")),
            "buys_24h": ((p.get("txns") or {}).get("h24") or {}).get("buys"), "sells_24h": ((p.get("txns") or {}).get("h24") or {}).get("sells"),
            "fdv_usd": _f(p.get("fdv")), "market_cap_usd": _f(p.get("marketCap")),
            "pair_created": datetime.fromtimestamp(created / 1000, timezone.utc).isoformat() if created else None,
        })
    return out


GOPLUS_CHAINS = {"ethereum": "1", "bsc": "56", "base": "8453", "arbitrum": "42161", "polygon": "137"}


def goplus_token_security(chain: str, address: str, transport=None) -> dict:
    """Contract safety checks from GoPlus Security (public, no key)."""
    try:
        with _client(transport) as c:
            if chain == "solana":
                r = c.get("https://api.gopluslabs.io/api/v1/solana/token_security", params={"contract_addresses": address})
            elif chain in GOPLUS_CHAINS:
                r = c.get(f"https://api.gopluslabs.io/api/v1/token_security/{GOPLUS_CHAINS[chain]}", params={"contract_addresses": address})
            else:
                raise SourceError(f"Contract checks are not available for the {chain} network.")
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"GoPlus unavailable ({type(e).__name__}).") from e
    result = r.json().get("result") or {}
    data = result.get(address) or result.get(address.lower()) or next(iter(result.values()), None)
    if not data:
        raise SourceError("No contract safety data for this token yet.")
    return data
