"""Which markets each kind of account may trade, and how MarketMind names them at each broker.
Research covers every market; trading is narrower on purpose."""
from app.market.universe import UNIVERSE_BY_SYMBOL

CRYPTO_EXCHANGES = ("binance", "bybit", "okx")


def allowed(symbol: str, provider: str, environment: str) -> tuple[bool, str]:
    m = UNIVERSE_BY_SYMBOL.get(symbol)
    if not m:
        return False, "Unknown market."
    cls, sub = m["asset_class"], m.get("sub_class")
    if provider == "paper":
        if not m["data_source"]:
            return False, "No live price for this market, so it can't be paper-traded."
        return True, "Paper accounts can trade any market with a live price."
    if provider in CRYPTO_EXCHANGES:
        if cls != "crypto":
            return False, f"{provider.title()} only trades crypto."
        if sub == "meme":
            return False, "Meme coins are research-only: too risky to trade automatically."
        return True, "Traded as a 1× USDT perpetual so the stop-loss sits at the exchange."
    if provider == "mt5":
        if cls == "forex":
            if sub == "exotic" and environment == "live":
                return False, "Exotic pairs have very wide spreads: demo only."
            return True, "Forex through your MT5 broker."
        if symbol == "XAUUSD":
            return True, "Gold through your MT5 broker."
        return False, "Only forex and gold are traded through MT5 for now."
    return False, "This account can't trade."


def exchange_symbol(symbol: str, provider: str) -> str:
    base = symbol.split("-")[0]
    return f"{base}-USDT-SWAP" if provider == "okx" else f"{base}USDT"


def quote_currency(symbol: str) -> str:
    m = UNIVERSE_BY_SYMBOL[symbol]
    if m["asset_class"] == "forex" or symbol == "XAUUSD":
        return symbol[3:6]
    return "USD"
