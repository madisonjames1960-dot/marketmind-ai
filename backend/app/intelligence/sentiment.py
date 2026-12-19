"""Headline mood, counted by fixed word lists — reproducible, no AI.
It is a rough signal: it only reads headlines, and it says so."""
import re

POSITIVE = ("rise", "rises", "rising", "gain", "gains", "rally", "rallies", "jump", "jumps", "surge", "surges", "climb", "climbs",
            "higher", "record high", "beats", "beat", "upgrade", "upgraded", "strong", "stronger", "soar", "soars", "rebound",
            "rebounds", "boost", "boosts", "bullish", "advance", "advances", "firmer", "strengthens", "tops")
NEGATIVE = ("fall", "falls", "falling", "drop", "drops", "slide", "slides", "slump", "slumps", "plunge", "plunges", "tumble",
            "tumbles", "lower", "misses", "miss", "downgrade", "downgraded", "weak", "weaker", "sink", "sinks", "selloff", "sell-off",
            "crash", "crashes", "bearish", "retreat", "retreats", "slips", "slip", "weakens", "losses", "loses", "fears")

# Words that point a headline at a market (or a currency, for forex).
CURRENCY_TERMS = {
    "USD": ("dollar", "greenback", "fed ", "federal reserve", "u.s. treasury", "us yields", "treasury yields"),
    "EUR": ("euro ", "euro,", "euro.", "ecb", "eurozone", "euro zone"), "GBP": ("sterling", "pound", "bank of england", "boe "),
    "JPY": ("yen", "bank of japan", "boj "), "CHF": ("swiss franc", "snb "), "AUD": ("aussie", "australian dollar", "rba "),
    "CAD": ("canadian dollar", "loonie", "bank of canada"), "NZD": ("kiwi", "new zealand dollar", "rbnz"),
    "ZAR": ("rand",), "MXN": ("peso",), "NGN": ("naira",),
}
MARKET_TERMS = {
    "XAUUSD": ("gold",), "SLV": ("silver",), "USO": ("oil", "crude", "opec", "brent"), "UNG": ("natural gas", "lng"),
    "BTC-USD": ("bitcoin", "btc"), "ETH-USD": ("ethereum", "ether "), "SOL-USD": ("solana",), "XRP-USD": ("xrp", "ripple"),
    "ADA-USD": ("cardano",), "AVAX-USD": ("avalanche",), "LINK-USD": ("chainlink",), "SUI-USD": (" sui ",),
    "DOGE-USD": ("dogecoin", "doge"), "SHIB-USD": ("shiba",), "PEPE-USD": ("pepe",), "BONK-USD": ("bonk",),
    "AAPL": ("apple",), "MSFT": ("microsoft",), "NVDA": ("nvidia",), "AMZN": ("amazon",), "GOOGL": ("alphabet", "google"),
    "META": ("meta platforms", "facebook", "meta "), "TSLA": ("tesla",), "JPM": ("jpmorgan",),
    "SPY": ("s&p 500", "s&p500", "wall street", "stocks"), "QQQ": ("nasdaq", "tech stocks"), "DIA": ("dow jones", "the dow"),
    "IWM": ("small caps", "russell 2000"), "XLK": ("tech stocks", "technology sector"), "XLE": ("energy stocks", "oil"),
    "XLF": ("bank stocks", "banks"), "GLD": ("gold",), "EFA": ("european stocks", "japanese stocks"), "EEM": ("emerging markets",),
}


def _tone(headline: str) -> int:
    words = re.findall(r"[a-z\-]+", headline.lower())
    text = " " + headline.lower() + " "
    pos = sum(1 for w in words if w in POSITIVE) + sum(1 for p in POSITIVE if " " in p and p in text)
    neg = sum(1 for w in words if w in NEGATIVE) + sum(1 for p in NEGATIVE if " " in p and p in text)
    return (pos > neg) - (neg > pos)


def _mentions(headline: str, terms) -> bool:
    t = " " + headline.lower() + " "
    return any(term in t for term in terms)


def market_mood(m: dict, headlines: list[str]) -> dict:
    """Net headline tone for one market: +1 per positive, -1 per negative headline.
    For forex pairs: good news for the first currency pushes the pair up, for the second pushes it down."""
    hits, net = 0, 0
    if m["asset_class"] == "forex":
        base, quote = m["data_symbol"][:3], m["data_symbol"][4:7]
        for h in headlines:
            for cur, sign in ((base, 1), (quote, -1)):
                if _mentions(h, CURRENCY_TERMS.get(cur, ())):
                    tone = _tone(h)
                    if tone:
                        hits += 1
                        net += tone * sign
    else:
        terms = MARKET_TERMS.get(m["symbol"], ())
        for h in headlines:
            if terms and _mentions(h, terms):
                tone = _tone(h)
                if tone:
                    hits += 1
                    net += tone
    return {"headlines_matched": hits, "net_tone": net, "method": "headline word count (rough)"}
