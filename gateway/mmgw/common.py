"""Shared helpers for the broker readers. Nothing here ever logs keys or request bodies."""
import time

import httpx

TIMEOUT = httpx.Timeout(15.0, connect=8.0)
STABLES = {"USDT", "USDC", "FDUSD", "BUSD", "TUSD", "DAI", "USD"}


class BrokerError(Exception):
    """A clean message that is safe to show the user (never contains keys)."""

    def __init__(self, code: str, message: str, broker_code=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.broker_code = broker_code


def f(v, default=None):
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def now_ms() -> int:
    return int(time.time() * 1000)


def iso_ms(ms) -> str | None:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ms) / 1000))
    except (TypeError, ValueError):
        return None


def mask(ref) -> str | None:
    s = str(ref or "").strip()
    return ("••••" + s[-4:]) if s else None


def empty_result(currency: str) -> dict:
    return {"account_ref": None, "currency": currency, "permissions": {}, "equity": None, "available": None,
            "margin_used": None, "unrealized_pl": None, "balances": [], "positions": [], "open_orders": [],
            "trades": [], "sections_failed": []}


def floor_step(value: float, step: float) -> float:
    """Round DOWN to the exchange's size step (rounding down can only lower the risk)."""
    if step <= 0:
        return value
    n = int(value / step + 1e-9)
    decimals = max(0, -int(f"{step:e}".split("e")[1]))
    return round(n * step, decimals + 2)


def fmt(v: float) -> str:
    return f"{v:.10f}".rstrip("0").rstrip(".")
