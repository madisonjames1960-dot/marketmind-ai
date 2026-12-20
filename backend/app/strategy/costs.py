"""Normal trading costs and smallest trade sizes for each market.

The spread + fee figures match the weekly report's cost table
(intelligence.scoring.round_trip_cost_pct). Slippage is extra: the price you really
get is usually a little worse than the price on the chart."""
from __future__ import annotations

from app.market.universe import UNIVERSE_BY_SYMBOL

SLIPPAGE_PCT = {  # per side, % of price
    ("forex", "major"): 0.005, ("forex", "minor"): 0.01, ("forex", "exotic"): 0.05,
    ("crypto", "major"): 0.05, ("crypto", "altcoin"): 0.1, ("crypto", "meme"): 0.2,
}


def default_costs(symbol: str) -> dict:
    """{spread_pct, fee_pct} are round trip (in and out together); slippage_pct is per side."""
    m = UNIVERSE_BY_SYMBOL[symbol]
    cls, sub = m["asset_class"], m.get("sub_class")
    if cls == "crypto":
        spread, fee = 0.05, 0.8  # Coinbase: small spread + about 0.4% taker fee each way
    elif cls == "forex":
        spread = 0.6 if symbol == "USDNGN" else {"major": 0.02, "minor": 0.04, "exotic": 0.2}[sub]
        fee = 0.0
    elif symbol == "XAUUSD":
        spread, fee = 0.05, 0.0
    else:  # US stocks and funds: commission-free apps, spread only (index funds trade a bit tighter)
        spread, fee = (0.05 if cls in ("stock", "commodity") else 0.03), 0.0
    slip = 0.1 if symbol == "USDNGN" else SLIPPAGE_PCT.get((cls, sub), 0.01)
    return {"spread_pct": spread, "fee_pct": fee, "slippage_pct": slip, "overnight_pct": 0.0}


def min_size(symbol: str) -> dict:
    """The smallest trade a typical broker accepts.
    kind 'units': forex in units of the first currency (1,000 = one micro lot), gold in ounces.
    kind 'money': crypto and US shares can be bought in small pieces, so the limit is a money amount."""
    m = UNIVERSE_BY_SYMBOL[symbol]
    if m["asset_class"] == "forex":
        return {"kind": "units", "value": 1000.0, "label": "1,000 units (0.01 lot), the usual smallest forex trade"}
    if symbol == "XAUUSD":
        return {"kind": "units", "value": 1.0, "label": "1 ounce (0.01 lot), the usual smallest gold trade"}
    if m["asset_class"] == "crypto":
        return {"kind": "money", "value": 1.0, "label": "$1, Coinbase's usual smallest order"}
    return {"kind": "money", "value": 1.0, "label": "$1, using fractional shares (most US share apps allow them)"}


def pip_size(symbol: str) -> float:
    m = UNIVERSE_BY_SYMBOL[symbol]
    return float(m.get("tick_size") or 0.0001) if m["asset_class"] == "forex" else float(m.get("tick_size") or 0.01)


def quote_currency(symbol: str) -> str:
    return UNIVERSE_BY_SYMBOL[symbol].get("quote_currency") or "USD"


# For forex crosses, money made in the second currency is turned into US dollars with this pair.
CONVERSION = {"GBP": ("GBPUSD", False), "JPY": ("USDJPY", True), "CHF": ("USDCHF", True), "EUR": ("EURUSD", False),
              "AUD": ("AUDUSD", False), "CAD": ("USDCAD", True), "NZD": ("NZDUSD", False), "ZAR": ("USDZAR", True),
              "MXN": ("USDMXN", True), "NGN": ("USDNGN", True)}


def conversion_pair(symbol: str) -> tuple[str, bool] | None:
    """(pair, invert) to turn the quote currency into USD, or None when it is already USD
    or the pair itself does the job (USD/JPY: divide by its own price)."""
    q = quote_currency(symbol)
    if q == "USD":
        return None
    if symbol.startswith("USD"):
        return None
    return CONVERSION.get(q)
