"""Live prices and currency conversion for trading. Uses the same market-data service as research."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.market import service as market
from app.strategy.costs import CONVERSION, default_costs, quote_currency


def price_now(db: Session, symbol: str) -> float | None:
    try:
        q = market.get_quote(db, symbol)
    except Exception:
        return None
    if q.get("stale"):
        return None
    p = q.get("price")
    return float(p) if p else None


def quote_to_usd(db: Session, symbol: str, price: float) -> float | None:
    """How many US dollars one unit of the symbol's quote currency is worth."""
    cur = quote_currency(symbol)
    if cur == "USD":
        return 1.0
    pair, invert = CONVERSION.get(cur, (None, False))
    if not pair:
        return None
    p = price if pair == symbol else price_now(db, pair)
    if not p:
        return None
    return 1 / p if invert else p


def half_spread(symbol: str, price: float) -> float:
    c = default_costs(symbol)
    return price * (c["spread_pct"] / 2 + c["slippage_pct"]) / 100
