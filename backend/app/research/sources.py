"""Research sources: news, web search and public social discussions.
All outside text is untrusted data. Every item keeps its URL, publisher,
publication time, retrieval time and a reliability category."""
import base64
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.market.sources import SourceError, SourceNotConfigured, now_iso
from app.models import ResearchSource

# Reliability categories (from the product spec)
OFFICIAL = "official_primary"
PUBLISHER = "recognised_financial_publisher"
ANALYST = "established_analyst"
VERIFIED_ORG = "verified_company_or_project"
SOCIAL = "public_social_discussion"
UNVERIFIED = "anonymous_or_unverified"

CATEGORY_LABELS = {
    OFFICIAL: "Official source", PUBLISHER: "Recognised financial publisher", ANALYST: "Established analyst",
    VERIFIED_ORG: "Company / project source", SOCIAL: "Public social discussion", UNVERIFIED: "Unverified",
}

_OFFICIAL = ("federalreserve.gov", "ecb.europa.eu", "bankofengland.co.uk", "boj.or.jp", "cbn.gov.ng", "bls.gov", "bea.gov",
             "sec.gov", "cftc.gov", "treasury.gov", "imf.org", "worldbank.org", "ons.gov.uk", "eurostat.ec.europa.eu",
             "census.gov", "snb.ch", "rba.gov.au", "bankofcanada.ca", "nigerianstat.gov.ng", "cmegroup.com", "nasdaq.com", "nyse.com")
_PUBLISHERS = ("reuters.com", "bloomberg.com", "ft.com", "wsj.com", "cnbc.com", "marketwatch.com", "economist.com", "barrons.com",
               "apnews.com", "bbc.co.uk", "bbc.com", "nikkei.com", "fxstreet.com", "forexlive.com", "coindesk.com", "theblock.co",
               "investing.com", "finance.yahoo.com", "businessday.ng", "nairametrics.com", "kitco.com", "seekingalpha.com",
               "fortune.com", "forbes.com", "axios.com", "cointelegraph.com", "decrypt.co")
_ANALYSTS = ("goldmansachs.com", "jpmorgan.com", "morganstanley.com", "ing.com", "think.ing.com", "blackrock.com",
             "morningstar.com", "spglobal.com", "moodys.com", "fitchratings.com", "glassnode.com", "messari.io", "kaiko.com")
_SOCIAL = ("reddit.com", "x.com", "twitter.com", "t.me", "telegram.org", "youtube.com", "tiktok.com", "facebook.com",
           "discord.com", "medium.com", "substack.com", "stocktwits.com", "tradingview.com")


def domain_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


_PUBLISHER_NAMES = {"reuters", "bloomberg", "cnbc", "marketwatch", "financial times", "ft", "wall street journal", "wsj",
                    "the economist", "barron's", "associated press", "ap", "bbc", "nikkei", "fxstreet", "forexlive", "coindesk",
                    "the block", "investing.com", "yahoo", "yahoo finance", "businessday", "nairametrics", "kitco", "seeking alpha",
                    "fortune", "forbes", "axios", "cointelegraph", "decrypt", "benzinga", "motley fool", "morningstar"}
_AGGREGATORS = ("finnhub.io",)


def classify(url: str, publisher: str | None = None) -> str:
    d = domain_of(url)
    if publisher and (any(d == a or d.endswith("." + a) for a in _AGGREGATORS) or classify(url) == UNVERIFIED):
        if publisher.strip().lower() in _PUBLISHER_NAMES:
            return PUBLISHER

    def match(lst):
        return any(d == x or d.endswith("." + x) for x in lst)
    if d.endswith(".gov") or d.endswith(".gov.uk") or d.endswith(".gov.ng") or match(_OFFICIAL):
        return OFFICIAL
    if match(_PUBLISHERS):
        return PUBLISHER
    if match(_ANALYSTS):
        return ANALYST
    if match(_SOCIAL):
        return SOCIAL
    if any(k in d for k in ("investor", "ir.")) or d.startswith("ir."):
        return VERIFIED_ORG
    return UNVERIFIED


def _client(transport):
    return httpx.Client(timeout=15, transport=transport, headers={"user-agent": "MarketMindAI/0.2 (research)"})


def _iso(ts) -> str | None:
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def age_label(published: str | None) -> str:
    if not published:
        return "publication date unknown"
    try:
        dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return "publication date unknown"
    hours = (datetime.now(timezone.utc) - dt).total_seconds() / 3600
    if hours < 1:
        return "less than 1 hour old"
    if hours < 48:
        return f"{hours:.0f} hours old"
    return f"{hours / 24:.0f} days old" + (" — OLD, not current news" if hours > 24 * 7 else "")


# ---------------------------------------------------------------- news

def finnhub_news(transport=None, symbol: str | None = None, category: str = "general", limit: int = 15) -> list[dict]:
    key = get_settings().finnhub_api_key
    if not key:
        raise SourceNotConfigured("News needs FINNHUB_API_KEY (free). It is not added yet.")
    try:
        with _client(transport) as c:
            if symbol:
                today = date.today()
                r = c.get("https://finnhub.io/api/v1/company-news",
                          params={"symbol": symbol, "from": (today - timedelta(days=7)).isoformat(), "to": today.isoformat(), "token": key})
            else:
                r = c.get("https://finnhub.io/api/v1/news", params={"category": category, "token": key})
            if r.status_code == 429:
                raise SourceError("Finnhub free limit reached. Try again shortly.")
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"News source unavailable ({type(e).__name__}).") from e
    items = []
    for a in (r.json() or [])[:limit]:
        url = a.get("url") or ""
        if not url.startswith("http"):
            continue
        published = _iso(a.get("datetime"))
        items.append({"title": (a.get("headline") or "")[:300], "url": url, "publisher": a.get("source") or domain_of(url),
                      "published_at": published, "age": age_label(published), "excerpt": (a.get("summary") or "")[:500],
                      "category": classify(url, a.get("source")), "related": [x for x in (a.get("related") or "").split(",") if x][:5]})
    return items


# ---------------------------------------------------------------- web search

def tavily_search(query: str, transport=None, topic: str = "general", days: int | None = None) -> list[dict]:
    key = get_settings().tavily_api_key
    if not key:
        raise SourceNotConfigured("Web search needs TAVILY_API_KEY (free). It is not added yet.")
    body = {"api_key": key, "query": query[:300], "max_results": 8, "topic": "news" if topic == "news" else "general"}
    if days and body["topic"] == "news":
        body["days"] = days
    try:
        with _client(transport) as c:
            r = c.post("https://api.tavily.com/search", json=body)
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"Web search failed ({type(e).__name__}).") from e
    out = []
    for x in r.json().get("results", []):
        url = x.get("url") or ""
        if not url.startswith("http"):
            continue
        published = x.get("published_date")
        out.append({"title": (x.get("title") or "")[:300], "url": url, "publisher": domain_of(url), "published_at": published,
                    "age": age_label(published), "excerpt": (x.get("content") or "")[:600], "category": classify(url)})
    return out


# ---------------------------------------------------------------- social (Reddit official API)

def reddit_search(query: str, transport=None, subreddits: list[str] | None = None, limit: int = 12) -> list[dict]:
    s = get_settings()
    if not (s.reddit_client_id and s.reddit_client_secret):
        raise SourceNotConfigured("Reddit discussions need REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET (free). Not added yet.")
    auth = base64.b64encode(f"{s.reddit_client_id}:{s.reddit_client_secret}".encode()).decode()
    subs = "+".join(subreddits or ["CryptoCurrency", "Forex", "stocks", "wallstreetbets", "investing", "solana", "memecoins"])
    try:
        with _client(transport) as c:
            t = c.post("https://www.reddit.com/api/v1/access_token", data={"grant_type": "client_credentials"},
                       headers={"authorization": f"Basic {auth}"})
            t.raise_for_status()
            token = t.json().get("access_token")
            r = c.get(f"https://oauth.reddit.com/r/{subs}/search", params={"q": query[:200], "restrict_sr": 1, "sort": "new", "t": "week", "limit": limit},
                      headers={"authorization": f"Bearer {token}"})
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"Reddit unavailable ({type(e).__name__}).") from e
    posts = []
    for ch in r.json().get("data", {}).get("children", []):
        d = ch.get("data", {})
        created = _iso(d.get("created_utc"))
        posts.append({"title": (d.get("title") or "")[:300], "url": "https://www.reddit.com" + (d.get("permalink") or ""),
                      "subreddit": d.get("subreddit"), "score": d.get("score"), "comments": d.get("num_comments"),
                      "published_at": created, "age": age_label(created), "excerpt": (d.get("selftext") or "")[:300], "category": SOCIAL})
    return posts


def social_summary(posts: list[dict]) -> dict:
    """Simple, reproducible engagement numbers. Popularity ≠ financial significance."""
    if not posts:
        return {"posts": 0}
    now = datetime.now(timezone.utc)
    last24 = [p for p in posts if p.get("published_at") and (now - datetime.fromisoformat(p["published_at"])).total_seconds() < 86400]
    return {"posts": len(posts), "posts_last_24h": len(last24),
            "total_upvotes": sum(p.get("score") or 0 for p in posts), "total_comments": sum(p.get("comments") or 0 for p in posts),
            "note": "Social activity shows attention, not facts. Treat it as unverified."}


# ---------------------------------------------------------------- storage

def save_sources(db: Session, items: list[dict], found_by: str, related: list[str] | None = None) -> None:
    for it in items:
        published = None
        if it.get("published_at"):
            try:
                published = datetime.fromisoformat(str(it["published_at"]).replace("Z", "+00:00"))
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
            except ValueError:
                published = None
        stmt = insert(ResearchSource).values(
            url=it["url"][:1000], title=(it.get("title") or "")[:500], publisher=(it.get("publisher") or it.get("subreddit") or "")[:200],
            category=it.get("category", UNVERIFIED), published_at=published, excerpt=(it.get("excerpt") or "")[:2000],
            verification="official" if it.get("category") == OFFICIAL else "unverified",
            related_symbols=related or it.get("related") or [], found_by=found_by)
        db.execute(stmt.on_conflict_do_update(index_elements=["url"], set_={"retrieved_at": datetime.now(timezone.utc)}))


def label(items: list[dict]) -> list[dict]:
    return [{**it, "reliability": CATEGORY_LABELS.get(it.get("category"), "Unverified")} for it in items]


__all__ = ["finnhub_news", "tavily_search", "reddit_search", "social_summary", "save_sources", "classify", "label", "now_iso"]
