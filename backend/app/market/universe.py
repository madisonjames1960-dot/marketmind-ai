"""The eligible market universe. This list is independent of brokers (Rule 1):
every market here is researched from market-data sources, whether or not any
account can trade it.

data_source: where prices come from
  coinbase   – Coinbase Exchange public data (no key)
  twelvedata – Twelve Data (forex, metals, stocks/ETF history; free key)
  finnhub    – Finnhub (US stock & ETF quotes; free key)
  None       – no free source yet; listed so the gap is visible
"""

NO_BROKER = "No connected account can trade this yet (broker connections arrive in Phase 6)."

FX_HOURS = "24 hours, Sunday 22:00 to Friday 22:00 UTC"
CRYPTO_HOURS = "24/7"
US_HOURS = "Mon–Fri 14:30–21:00 UTC (US market hours)"


def _fx(sym: str, name: str, tier: str, note: str | None = None) -> dict:
    return {"symbol": sym.replace("/", ""), "name": name, "asset_class": "forex", "sub_class": tier,
            "venue": "OTC forex", "data_source": "twelvedata", "data_symbol": sym, "quote_currency": sym.split("/")[1],
            "trading_hours": FX_HOURS, "tick_size": 0.01 if "JPY" in sym else 0.0001, "notes": note}


def _crypto(sym: str, name: str, sub: str = "major", note: str | None = None) -> dict:
    return {"symbol": sym, "name": name, "asset_class": "crypto", "sub_class": sub, "venue": "Coinbase Exchange",
            "data_source": "coinbase", "data_symbol": sym, "quote_currency": "USD", "trading_hours": CRYPTO_HOURS, "notes": note}


def _us(sym: str, name: str, cls: str, sub: str, note: str | None = None) -> dict:
    return {"symbol": sym, "name": name, "asset_class": cls, "sub_class": sub, "venue": "US exchange",
            "data_source": "finnhub", "history_source": "twelvedata", "data_symbol": sym, "quote_currency": "USD",
            "trading_hours": US_HOURS, "tick_size": 0.01, "notes": note}


UNIVERSE: list[dict] = [
    # Forex — majors
    _fx("EUR/USD", "Euro / US Dollar", "major"), _fx("GBP/USD", "British Pound / US Dollar", "major"),
    _fx("USD/JPY", "US Dollar / Japanese Yen", "major"), _fx("USD/CHF", "US Dollar / Swiss Franc", "major"),
    _fx("AUD/USD", "Australian Dollar / US Dollar", "major"), _fx("USD/CAD", "US Dollar / Canadian Dollar", "major"),
    _fx("NZD/USD", "New Zealand Dollar / US Dollar", "major"),
    # Forex — minors
    _fx("EUR/GBP", "Euro / British Pound", "minor"), _fx("EUR/JPY", "Euro / Japanese Yen", "minor"),
    _fx("GBP/JPY", "British Pound / Japanese Yen", "minor"), _fx("AUD/JPY", "Australian Dollar / Japanese Yen", "minor"),
    _fx("EUR/CHF", "Euro / Swiss Franc", "minor"),
    # Forex — exotics (liquidity checked before any trading)
    _fx("USD/ZAR", "US Dollar / South African Rand", "exotic", "Wider spreads than majors."),
    _fx("USD/MXN", "US Dollar / Mexican Peso", "exotic", "Wider spreads than majors."),
    _fx("USD/NGN", "US Dollar / Nigerian Naira", "exotic", "Research only: very wide spreads and limited broker liquidity."),
    # Commodities
    {"symbol": "XAUUSD", "name": "Gold", "asset_class": "commodity", "sub_class": "metal", "venue": "OTC spot",
     "data_source": "twelvedata", "data_symbol": "XAU/USD", "quote_currency": "USD", "trading_hours": FX_HOURS, "tick_size": 0.01},
    {"symbol": "XAGUSD", "name": "Silver", "asset_class": "commodity", "sub_class": "metal", "venue": "OTC spot",
     "data_source": "twelvedata", "data_symbol": "XAG/USD", "quote_currency": "USD", "trading_hours": FX_HOURS, "tick_size": 0.001},
    _us("USO", "Crude Oil (via USO fund)", "commodity", "energy", "Tracked through the USO fund, which follows oil futures."),
    _us("UNG", "Natural Gas (via UNG fund)", "commodity", "energy", "Tracked through the UNG fund, which follows gas futures."),
    # Crypto
    _crypto("BTC-USD", "Bitcoin"), _crypto("ETH-USD", "Ethereum"), _crypto("SOL-USD", "Solana"),
    _crypto("XRP-USD", "XRP"), _crypto("ADA-USD", "Cardano", "altcoin"), _crypto("AVAX-USD", "Avalanche", "altcoin"),
    _crypto("LINK-USD", "Chainlink", "altcoin"), _crypto("SUI-USD", "Sui", "altcoin"),
    # Meme coins listed on a major exchange (new on-chain tokens are checked live with the meme-token tool)
    _crypto("DOGE-USD", "Dogecoin", "meme"), _crypto("SHIB-USD", "Shiba Inu", "meme"),
    _crypto("PEPE-USD", "Pepe", "meme"), _crypto("BONK-USD", "Bonk", "meme"),
    # Stocks
    _us("AAPL", "Apple", "stock", "tech"), _us("MSFT", "Microsoft", "stock", "tech"), _us("NVDA", "Nvidia", "stock", "tech"),
    _us("AMZN", "Amazon", "stock", "consumer"), _us("GOOGL", "Alphabet (Google)", "stock", "tech"),
    _us("META", "Meta Platforms", "stock", "tech"), _us("TSLA", "Tesla", "stock", "auto"), _us("JPM", "JPMorgan Chase", "stock", "finance"),
    # ETFs and index trackers
    _us("SPY", "S&P 500 (SPY fund)", "etf", "index"), _us("QQQ", "Nasdaq 100 (QQQ fund)", "etf", "index"),
    _us("DIA", "Dow Jones 30 (DIA fund)", "etf", "index"), _us("IWM", "Russell 2000 small caps (IWM)", "etf", "index"),
    _us("EFA", "Developed markets ex-US (EFA)", "etf", "international"), _us("EEM", "Emerging markets (EEM)", "etf", "international"),
    _us("XLK", "Tech sector (XLK)", "etf", "sector"), _us("XLE", "Energy sector (XLE)", "etf", "sector"),
    _us("XLF", "Financial sector (XLF)", "etf", "sector"), _us("GLD", "Gold fund (GLD)", "etf", "commodity"),
    # Derivatives — listed so the gap is visible. Real futures/options data needs a paid feed or a broker connection.
    {"symbol": "ES", "name": "S&P 500 E-mini futures", "asset_class": "derivative", "sub_class": "future", "venue": "CME",
     "data_source": None, "notes": "No free data source. Use SPY for research until a futures feed is connected."},
    {"symbol": "GC", "name": "Gold futures", "asset_class": "derivative", "sub_class": "future", "venue": "COMEX",
     "data_source": None, "notes": "No free data source. Use XAUUSD for research."},
    {"symbol": "CL", "name": "Crude oil futures", "asset_class": "derivative", "sub_class": "future", "venue": "NYMEX",
     "data_source": None, "notes": "No free data source. Use USO for research."},
    {"symbol": "OPTIONS", "name": "Stock & ETF options", "asset_class": "derivative", "sub_class": "option", "venue": "US options exchanges",
     "data_source": None, "notes": "Options chains need a broker connection (Interactive Brokers, Phase 6)."},
]

for _m in UNIVERSE:
    _m.setdefault("history_source", _m.get("data_source"))
    _m["can_research"] = _m.get("data_source") is not None
    _m["can_trade"] = False
    _m["trade_status"] = NO_BROKER
    for k in ("sub_class", "venue", "data_symbol", "quote_currency", "trading_hours", "tick_size", "notes"):
        _m.setdefault(k, None)
    # Filled in from broker specs in Phase 6 — never guessed.
    for k in ("lot_size", "min_order_size", "max_leverage", "margin_requirement"):
        _m.setdefault(k, None)

UNIVERSE_BY_SYMBOL = {m["symbol"]: m for m in UNIVERSE}

ASSET_CLASSES = {
    "forex": "Forex", "commodity": "Commodities", "crypto": "Crypto", "stock": "Stocks",
    "etf": "ETFs & Indices", "derivative": "Futures & Options",
}


def find(query: str) -> dict | None:
    """Match '  eur/usd ', 'EURUSD', 'btc', 'gold', 'apple' etc. to a market."""
    q = query.strip().upper().replace(" ", "")
    if not q:
        return None
    for cand in (q, q.replace("/", ""), q.replace("/", "-"), f"{q}-USD", f"{q}USD"):
        if cand in UNIVERSE_BY_SYMBOL:
            return UNIVERSE_BY_SYMBOL[cand]
    aliases = {"GOLD": "XAUUSD", "SILVER": "XAGUSD", "OIL": "USO", "CRUDE": "USO", "GAS": "UNG", "NATURALGAS": "UNG",
               "BITCOIN": "BTC-USD", "ETHEREUM": "ETH-USD", "SP500": "SPY", "S&P500": "SPY", "NASDAQ": "QQQ", "DOW": "DIA"}
    if q in aliases:
        return UNIVERSE_BY_SYMBOL[aliases[q]]
    for m in UNIVERSE:
        if m["name"].upper().replace(" ", "").startswith(q):
            return m
    return None
