"""The AI team. The coordinator picks a specialist with simple, predictable
keyword rules (no AI guessing), so the routing is easy to test and explain."""
import re

AGENTS = [
    {"code": "orchestrator", "letter": None, "name": "MarketMind Coordinator", "live_phase": 1,
     "role": "Understands your request, picks the right specialist, combines findings and explains conclusions."},
    {"code": "tutor", "letter": None, "name": "MarketMind Tutor", "live_phase": 1,
     "role": "Teaches trading and investing from zero, and shows how to use MarketMind step by step, in the simplest words."},
    {"code": "global_market", "letter": "A", "name": "Global Market Analyst", "live_phase": 2,
     "role": "Compares asset classes, tracks unusual activity, liquidity, volatility and macro developments."},
    {"code": "forex_macro", "letter": "B", "name": "Forex & Macro Analyst", "live_phase": 2,
     "role": "Currency strength, central banks, inflation, jobs data, interest rates, gold and commodity links."},
    {"code": "crypto", "letter": "C", "name": "Crypto Analyst", "live_phase": 2,
     "role": "Crypto momentum, volume, liquidity, market structure, funding rates and open interest."},
    {"code": "meme_coin", "letter": "D", "name": "Meme Coin Safety Analyst", "live_phase": 2,
     "role": "New tokens, liquidity, holder concentration, honeypots, contract risks, suspicious wallets."},
    {"code": "equity_etf", "letter": "E", "name": "Stocks & ETF Analyst", "live_phase": 2,
     "role": "Stocks, ETFs, sectors, earnings, relative strength and corporate news."},
    {"code": "quant", "letter": "F", "name": "Quant Strategy Analyst", "live_phase": 5,
     "role": "Backtesting, walk-forward tests, overfitting checks and strategy comparison."},
    {"code": "news", "letter": "G", "name": "Financial News Analyst", "live_phase": 2,
     "role": "Current financial news, economic announcements, separating facts from speculation."},
    {"code": "social", "letter": "H", "name": "Social Sentiment Analyst", "live_phase": 2,
     "role": "Public discussions, trending narratives, sentiment shifts and possible manipulation."},
    {"code": "risk", "letter": "I", "name": "Portfolio & Risk Analyst", "live_phase": 7,
     "role": "Exposure, correlation, drawdown, position sizes and loss limits."},
    {"code": "execution", "letter": "J", "name": "Trade Execution Agent", "live_phase": 7,
     "role": "Submits only validated, risk-approved orders. Cannot invent signals or override risk limits."},
]

AGENTS_BY_CODE = {a["code"]: a for a in AGENTS}

# Order matters: the more specific specialist is checked first.
_ROUTES: list[tuple[str, list[str]]] = [
    ("meme_coin", ["meme", "memecoin", "pump.fun", "honeypot", "rug", "rugpull", "pepe", "bonk", "wif", "doge", "shib", "token launch"]),
    ("tutor", ["how do i", "how can i", "how to ", "how does", "where do i", "where can i", "what is a ", "what is an ", "what is the difference",
               "what does", "what's a ", "explain", "teach me", "meaning of", "don't understand", "dont understand",
               "do not understand", "i'm new", "im new", "i am new", "beginner", "learn ", "tutor", "step by step"]),
    ("execution", ["place order", "execute", "buy now", "sell now", "open a trade", "close my", "enter trade", "submit order"]),
    ("risk", ["risk", "position size", "lot size", "drawdown", "stop loss", "stop-loss", "exposure", "leverage", "margin", "loss limit"]),
    ("quant", ["market mind", "market type", "regime", "backtest", "back-test", "strategy", "win rate", "sharpe", "walk-forward", "overfit", "expectancy", "profit factor"]),
    ("social", ["twitter", " x ", "on x", "reddit", "telegram", "sentiment", "trending", "influencer", "hype"]),
    ("news", ["news", "headline", "announcement", "report today", "cpi", "nfp", "fomc", "calendar", "earnings date"]),
    ("crypto", ["bitcoin", "btc", "ethereum", "eth", "crypto", "solana", "sol", "altcoin", "binance", "funding rate", "open interest", "xrp"]),
    ("forex_macro", ["forex", "fx", "eurusd", "eur/usd", "gbpusd", "usdjpy", "currency", "dollar", "central bank", "interest rate", "fed",
                     "ecb", "inflation", "gold", "xau", "oil", "pip", "pips", "naira"]),
    ("equity_etf", ["stock", "stocks", "share", "shares", "etf", "s&p", "nasdaq", "dow", "apple", "tesla", "nvidia", "sector", "earnings"]),
    ("global_market", ["which market", "best market", "focus on", "this week", "markets", "compare", "outlook", "opportunit"]),
]


def route(message: str) -> str:
    text = " " + re.sub(r"\s+", " ", message.lower()) + " "
    for code, words in _ROUTES:
        for w in words:
            if (len(w) <= 4 and re.search(rf"(?<![a-z0-9]){re.escape(w.strip())}(?![a-z0-9])", text)) or (len(w) > 4 and w in text):
                return code
    return "orchestrator"
