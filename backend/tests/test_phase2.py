"""Phase 2: market list, data sources, caching, measurements, meme checks, research."""
import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import text

from app.ai.tools import ToolContext, run_tool
from app.core.config import get_settings
from app.core.db import SessionLocal, engine
from app.market import analytics, service
from app.market.universe import UNIVERSE, UNIVERSE_BY_SYMBOL, find
from app.models import User
from app.research import sources as research


@pytest.fixture(autouse=True)
def clean_cache():
    yield
    with engine.begin() as c:
        c.execute(text("TRUNCATE market_cache, research_sources"))


@pytest.fixture
def keys(monkeypatch):
    s = get_settings()
    for k in ("twelvedata_api_key", "finnhub_api_key", "tavily_api_key", "reddit_client_id", "reddit_client_secret"):
        monkeypatch.setattr(s, k, "test-" + k)
    return s


def candles(n=120, start=100.0, step=1.0):
    d0 = date(2026, 6, 1)
    return [{"time": (d0 + timedelta(days=i)).isoformat(), "open": start + i * step, "high": start + i * step + 1,
             "low": start + i * step - 1, "close": start + i * step} for i in range(n)]


# ------------------------------------------------------------- universe (Rule 1)

def test_universe_is_independent_of_brokers():
    classes = {m["asset_class"] for m in UNIVERSE}
    assert classes == {"forex", "commodity", "crypto", "stock", "etf", "derivative"}
    assert all(m["can_trade"] is False for m in UNIVERSE)  # no brokers yet
    assert sum(m["can_research"] for m in UNIVERSE) >= 45  # researched anyway
    assert UNIVERSE_BY_SYMBOL["ES"]["can_research"] is False  # honest gap for futures
    assert len({m["symbol"] for m in UNIVERSE}) == len(UNIVERSE)


def test_market_lookup():
    assert find("eur/usd")["symbol"] == "EURUSD"
    assert find("gold")["symbol"] == "XAUUSD"
    assert find("btc")["symbol"] == "BTC-USD"
    assert find("Apple")["symbol"] == "AAPL"
    assert find("zzzz") is None


def test_intelligence_has_no_path_to_orders():
    """Rule 1: market and research code must never import broker or execution code."""
    import ast
    import pathlib
    for f in list(pathlib.Path("app/market").glob("*.py")) + list(pathlib.Path("app/research").glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mods = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
                for mod in mods:
                    assert not any(w in mod for w in ("execution", "broker", "orders", "app.risk")), f"{f}: {mod}"


# ------------------------------------------------------------- measurements

def test_measurements_are_deterministic_and_correct():
    c = candles(120)
    a, b = analytics.measure(c, "forex"), analytics.measure(c, "forex")
    assert a == b
    assert a["trend"] == "up" and a["last_close"] == 219.0
    assert a["return_1w_pct"] == round((219 / 214 - 1) * 100, 2)  # 5 trading days for forex
    assert analytics.measure(c, "crypto")["return_1w_pct"] == round((219 / 212 - 1) * 100, 2)  # 7 days for crypto
    assert a["position_in_1m_range_pct"] == 100.0


def test_measurements_need_enough_data():
    assert analytics.measure(candles(5), "stock")["enough_data"] is False


def test_downtrend():
    assert analytics.measure(candles(80, 300, -1), "stock")["trend"] == "down"


# ------------------------------------------------------------- sources + cache

def twelve_handler(calls):
    def h(req: httpx.Request):
        calls.append(req)
        p = dict(req.url.params)
        if req.url.path == "/quote":
            syms = p["symbol"].split(",")
            row = lambda s: {"symbol": s, "datetime": "2026-12-19", "close": "1.1000", "previous_close": "1.0890",
                             "percent_change": "1.01", "high": "1.11", "low": "1.08", "is_market_open": True}
            return httpx.Response(200, json=row(syms[0]) if len(syms) == 1 else {s: row(s) for s in syms})
        if req.url.path == "/time_series":
            vals = [{"datetime": c["time"], "open": str(c["open"]), "high": str(c["high"]), "low": str(c["low"]), "close": str(c["close"])}
                    for c in reversed(candles(100))]
            return httpx.Response(200, json={"status": "ok", "values": vals})
        if req.url.host == "finnhub.io" and req.url.path == "/api/v1/quote":
            return httpx.Response(200, json={"c": 250.5, "dp": -0.8, "h": 252, "l": 249, "t": 1797710000})
        return httpx.Response(404, json={})
    return h


def test_forex_quotes_batched_and_cached(keys, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "HTTP_TRANSPORT", httpx.MockTransport(twelve_handler(calls)))
    db = SessionLocal()
    syms = [m["symbol"] for m in UNIVERSE if m["asset_class"] == "forex"]  # 15 pairs
    first = service.get_quotes(db, syms)
    assert len(calls) == 1  # one batch request
    assert calls[0].url.params["symbol"].count(",") == service.TWELVE_BATCH - 1  # max 7 per minute-safe batch
    assert sum("price" in q for q in first.values()) == 7
    assert sum(q.get("pending") is True for q in first.values()) == 8  # rest wait for next refresh
    second = service.get_quotes(db, syms)  # same minute: only 1 credit left of 8
    assert len(calls) == 2 and calls[1].url.params["symbol"].count(",") == 0
    assert sum("price" in q for q in second.values()) == 8
    assert all(second[s].get("from_cache") for s in syms[:7])
    third = service.get_quotes(db, syms)  # budget used up: no request at all
    assert len(calls) == 2 and sum(q.get("pending") is True for q in third.values()) == 7
    db.close()


def test_budget_never_exceeds_free_limit(keys):
    db = SessionLocal()
    got = [service.take_twelve_credits(db, 3) for _ in range(5)]
    assert got == [3, 3, 2, 0, 0] and sum(got) == service.TWELVE_PER_MINUTE
    db.close()


def test_http_429_uses_last_known_price_on_detail(keys, monkeypatch, logged_in):
    monkeypatch.setattr(service, "HTTP_TRANSPORT", httpx.MockTransport(twelve_handler([])))
    first = logged_in.get("/api/markets/detail/XAUUSD").json()
    assert first["quote"]["price"] == 1.1 and first["measurements"]["enough_data"]
    with engine.begin() as c:
        c.execute(text("UPDATE market_cache SET fetched_at = now() - interval '7 hours' WHERE kind <> 'budget'"))
        c.execute(text("DELETE FROM market_cache WHERE kind = 'budget'"))
    monkeypatch.setattr(service, "HTTP_TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(429, text="Too many requests")))
    again = logged_in.get("/api/markets/detail/XAUUSD").json()
    assert again["quote"]["stale"] is True and "8 requests per minute" in again["quote"]["stale_reason"]
    assert again["measurements"]["enough_data"] and len(again["candles"]) == 100  # old chart kept


def test_news_reliability_from_publisher_name_for_aggregator_links(logged_in, keys):
    ts = int(datetime.now(timezone.utc).timestamp())
    h = lambda req: httpx.Response(200, json=[{"headline": "x", "url": "https://finnhub.io/api/news?id=9", "source": "Reuters", "datetime": ts}])
    items = research.finnhub_news(httpx.MockTransport(h))
    assert items[0]["category"] == research.PUBLISHER


def test_missing_key_is_honest(monkeypatch):
    monkeypatch.setattr(get_settings(), "twelvedata_api_key", "")
    db = SessionLocal()
    q = service.get_quotes(db, ["EURUSD"])["EURUSD"]
    assert q["not_configured"] is True and "TWELVEDATA_API_KEY" in q["error"]
    db.close()


def test_rate_limit_falls_back_to_last_known_price(keys, monkeypatch):
    db = SessionLocal()
    monkeypatch.setattr(service, "HTTP_TRANSPORT", httpx.MockTransport(twelve_handler([])))
    service.get_quotes(db, ["XAUUSD"])
    with engine.begin() as c:
        c.execute(text("UPDATE market_cache SET fetched_at = now() - interval '1 hour'"))
    monkeypatch.setattr(service, "HTTP_TRANSPORT", httpx.MockTransport(
        lambda r: httpx.Response(200, json={"status": "error", "code": 429, "message": "limit"})))
    q = service.get_quotes(db, ["XAUUSD"])["XAUUSD"]
    assert q["stale"] is True and q["price"] == 1.1 and "8 requests per minute" in q["stale_reason"]
    db.close()


def test_stock_quote_from_finnhub_and_history_from_twelvedata(keys, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "HTTP_TRANSPORT", httpx.MockTransport(twelve_handler(calls)))
    db = SessionLocal()
    assert service.get_quote(db, "AAPL")["price"] == 250.5
    m = service.get_measurements(db, "AAPL")
    assert m["enough_data"] and m["history_source"] == "Twelve Data"
    service.get_measurements(db, "AAPL")  # cached for 6h
    assert [c.url.path for c in calls].count("/time_series") == 1
    db.close()


def test_futures_have_no_source():
    db = SessionLocal()
    assert service.get_quotes(db, ["ES"])["ES"]["unavailable"] is True
    db.close()


# ------------------------------------------------------------- meme coins

def pair(**kw):
    base = {"chain": "solana", "symbol": "MOON", "token_address": "So1Moon", "liquidity_usd": 8000, "volume_24h_usd": 900000,
            "buys_24h": 400, "sells_24h": 0, "pair_created": (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()}
    return {**base, **kw}


def test_meme_flags_catch_danger_signs():
    r = analytics.meme_risk_flags(pair(), {"is_honeypot": "1", "sell_tax": "0.25", "holders": [{"percent": "0.4"}, {"percent": "0.3"}]})
    text_ = " ".join(r["red_flags"])
    assert r["risk_level"] == "high"
    for s in ("Low liquidity", "Very new", "no sells", "HONEYPOT", "Sell tax is 25%", "Top 10 personal wallets hold 70%"):
        assert s in text_, s


def test_meme_never_called_safe():
    r = analytics.meme_risk_flags(pair(liquidity_usd=5e6, volume_24h_usd=1e6, sells_24h=300,
                                       pair_created=(datetime.now(timezone.utc) - timedelta(days=200)).isoformat()), {})
    assert r["risk_level"] == "no major flags found"
    assert any("No check can prove a token is safe" in n for n in r["notes"])
    assert "safe" not in r["risk_level"]


def test_meme_without_contract_data_says_unknown():
    assert any("UNKNOWN" in n for n in analytics.meme_risk_flags(pair(), None)["notes"])


def test_check_meme_token_tool(logged_in):
    def h(req):
        if "dexscreener" in req.url.host:
            return httpx.Response(200, json={"pairs": [
                {"chainId": "solana", "dexId": "raydium", "url": "https://dexscreener.com/x", "baseToken": {"address": "A1", "symbol": "WIF", "name": "dogwifhat"},
                 "priceUsd": "1.5", "liquidity": {"usd": 9_000_000}, "volume": {"h24": 3_000_000}, "txns": {"h24": {"buys": 900, "sells": 850}},
                 "pairCreatedAt": 1700000000000},
                {"chainId": "solana", "baseToken": {"address": "FAKE", "symbol": "WIF", "name": "copy"}, "liquidity": {"usd": 900}}]})
        if "gopluslabs" in req.url.host:
            assert req.url.path == "/api/v1/solana/token_security"
            return httpx.Response(200, json={"result": {"A1": {"mintable": {"status": "0"}, "freezable": {"status": "0"}}}})
        return httpx.Response(404)
    db = SessionLocal()
    user = db.query(User).first()
    r = run_tool(ToolContext(db=db, user=user, transport=httpx.MockTransport(h)), "check_meme_token", {"query": "WIF"})
    assert r["token"]["token_address"] == "A1"  # picks the most actively traded pair
    assert "2 different tokens use the symbol WIF" in r["copycat_warning"]
    db.close()


# ------------------------------------------------------------- research

def test_reliability_categories():
    assert research.classify("https://www.reuters.com/markets/x") == research.PUBLISHER
    assert research.classify("https://www.federalreserve.gov/newsevents") == research.OFFICIAL
    assert research.classify("https://data.bls.gov/x") == research.OFFICIAL
    assert research.classify("https://old.reddit.com/r/forex") == research.SOCIAL
    assert research.classify("https://think.ing.com/fx") == research.ANALYST
    assert research.classify("https://unknown-blog.xyz/post") == research.UNVERIFIED


def test_old_news_is_marked_old():
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    assert "OLD, not current news" in research.age_label(old)
    assert "hours old" in research.age_label((datetime.now(timezone.utc) - timedelta(hours=3)).isoformat())
    assert research.age_label(None) == "publication date unknown"


def test_news_tool_saves_sources_with_reliability(logged_in, keys):
    ts = int(datetime.now(timezone.utc).timestamp()) - 3600

    def h(req):
        assert req.url.path == "/api/v1/news" and req.url.params["category"] == "forex"
        return httpx.Response(200, json=[
            {"headline": "Dollar slips after CPI", "url": "https://www.reuters.com/a", "source": "Reuters", "datetime": ts, "summary": "..."},
            {"headline": "Bad link", "url": "javascript:alert(1)", "datetime": ts}])
    db = SessionLocal()
    user = db.query(User).first()
    r = run_tool(ToolContext(db=db, user=user, transport=httpx.MockTransport(h)), "search_news", {"category": "forex"})
    db.commit()
    items = r["data"]["results"]
    assert len(items) == 1 and items[0]["reliability"] == "Recognised financial publisher" and "hours old" in items[0]["age"]
    with engine.connect() as c:
        row = c.execute(text("select url, category, publisher, published_at is not null, found_by from research_sources")).first()
    assert tuple(row) == ("https://www.reuters.com/a", research.PUBLISHER, "Reuters", True, "news")
    db.close()


def test_social_tool_uses_official_reddit_api_and_labels_unverified(logged_in, keys):
    created = datetime.now(timezone.utc).timestamp() - 600

    def h(req):
        if req.url.path == "/api/v1/access_token":
            assert req.headers["authorization"].startswith("Basic ")
            return httpx.Response(200, json={"access_token": "tok"})
        assert req.url.host == "oauth.reddit.com" and req.headers["authorization"] == "Bearer tok"
        return httpx.Response(200, json={"data": {"children": [{"data": {"title": "SOL to the moon", "permalink": "/r/solana/1",
                                                                          "subreddit": "solana", "score": 120, "num_comments": 40, "created_utc": created}}]}})
    db = SessionLocal()
    user = db.query(User).first()
    r = run_tool(ToolContext(db=db, user=user, transport=httpx.MockTransport(h)), "get_social_discussions", {"query": "solana"})
    d = r["data"]
    assert d["results"][0]["reliability"] == "Public social discussion"
    assert d["engagement"]["posts_last_24h"] == 1 and "not facts" in d["engagement"]["note"]
    assert "paid" in d["x_twitter"]
    db.close()


# ------------------------------------------------------------- pages

def test_market_pages(logged_in, keys, monkeypatch):
    monkeypatch.setattr(service, "HTTP_TRANSPORT", httpx.MockTransport(twelve_handler([])))
    m = logged_in.get("/api/markets").json()
    assert len(m["markets"]) == len(UNIVERSE) and m["sources"]["coinbase"] is True
    q = logged_in.get("/api/markets/quotes", params={"asset_class": "etf"}).json()
    assert q["quotes"]["SPY"]["price"] == 250.5
    d = logged_in.get("/api/markets/detail/XAUUSD").json()
    assert d["measurements"]["enough_data"] and len(d["candles"]) == 100 and d["market"]["can_trade"] is False
    assert logged_in.get("/api/markets/detail/NOPE").status_code == 404
    assert logged_in.get("/api/markets/quotes", params={"asset_class": "bananas"}).status_code == 422


def test_market_pages_need_login(client):
    assert client.get("/api/markets").status_code == 401
    assert client.get("/api/research/news").status_code == 401


def test_main_pair_is_most_traded_not_biggest_claimed_liquidity():
    fake = {"token_address": "ETHCOPY", "liquidity_usd": 216_000_000, "volume_24h_usd": 0}
    real = {"token_address": "SOLREAL", "liquidity_usd": 9_000_000, "volume_24h_usd": 4_000_000}
    assert analytics.pick_main_pair([fake, real])["token_address"] == "SOLREAL"
    flags = analytics.meme_risk_flags(fake, None)["red_flags"]
    assert any("may not be real" in f for f in flags)


def test_pool_and_bridge_contracts_not_counted_as_holders():
    sec = {"holders": [{"percent": "0.9", "is_contract": 1}, {"percent": "0.05", "is_contract": 0}]}
    r = analytics.meme_risk_flags(pair(liquidity_usd=5e6, volume_24h_usd=1e6, sells_24h=200,
                                       pair_created=(datetime.now(timezone.utc) - timedelta(days=300)).isoformat()), sec)
    assert not any("Top 10" in f for f in r["red_flags"])
