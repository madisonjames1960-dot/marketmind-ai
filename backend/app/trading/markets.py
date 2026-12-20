"""Which markets each kind of account can trade, and how a market is named at each broker.

- Paper account: every market MarketMind has live prices for (forex, gold, crypto, US shares and funds).
- Binance, Bybit, OKX: crypto only, bought with USDT on the spot market. BUY ONLY: no shorting, no
  borrowing, no leverage. The stop-loss is placed at the exchange right after the buy.
- MetaTrader 5: forex pairs and gold. The connector on the user's PC finds the broker's own name for the
  symbol (some brokers add letters, like EURUSDm) and works out the lot size."""
from __future__ import annotations

from app.market.universe import UNIVERSE_BY_SYMBOL

CRYPTO_EXCHANGES = ("binance", "bybit", "okx")
MT5_COMMODITIES = ("XAUUSD",)


def market(symbol: str) -> dict | None:
    return UNIVERSE_BY_SYMBOL.get(symbol)


def can_trade(provider: str, symbol: str, side: str) -> tuple[bool, str]:
    """(allowed, plain reason when not)."""
    m = market(symbol)
    if not m:
        return False, "This market is not on MarketMind's list."
    if provider == "paper":
        if not m.get("data_source") or m["asset_class"] == "derivative":
            return False, f"{m['name']} has no live price source, so it can't be paper traded."
        return True, ""
    if provider in CRYPTO_EXCHANGES:
        if m["asset_class"] != "crypto":
            return False, f"{provider.title()} accounts can only trade crypto."
        if side != "buy":
            return False, "Crypto exchange accounts are buy-only in MarketMind (no shorting, no borrowing)."
        return True, ""
    if provider == "mt5":
        if m["asset_class"] == "forex" or symbol in MT5_COMMODITIES:
            return True, ""
        return False, "MetaTrader 5 accounts trade forex pairs and gold in MarketMind."
    return False, "This account can't trade."


def broker_symbol(provider: str, symbol: str) -> str:
    """Exchange symbol for crypto (BTC-USD → BTCUSDT; OKX uses BTC-USDT). For MT5 the PC connector
    resolves the final name; we send the plain pair (EURUSD)."""
    m = market(symbol) or {}
    if provider in CRYPTO_EXCHANGES:
        base = symbol.split("-")[0]
        return f"{base}-USDT" if provider == "okx" else f"{base}USDT"
    return m.get("data_symbol", symbol).replace("/", "") if provider == "mt5" else symbol


def money_kind(provider: str, environment: str) -> str:
    if provider == "paper":
        return "paper"
    return "real" if environment == "live" else "demo"
