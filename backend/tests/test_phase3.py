"""Phase 3: scoring, regimes, calendar, weekly report, schedule, alerts."""
import json
import math
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import func, select, text

from app.ai.tools import ToolContext, run_tool
from app.core.config import get_settings
from app.core.db import SessionLocal, engine
from app.intelligence import calendar as cal
from app.intelligence import jobs, report as rep, scoring
from app.intelligence.sentiment import market_mood
from app.market import service
from app.market.analytics import measure
from app.market.universe import UNIVERSE_BY_SYMBOL as U
from app.models import User, WeeklyReport

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # a Monday


@pytest.fixture(autouse=True)
def clean():
    yield
    with engine.begin() as c:
        c.execute(text("TRUNCATE market_cache, research_sources, weekly_reports, market_scores, notifications CASCADE"))


def series(n=150, start=100.0, drift=0.004, wiggle=0.006, seed=1):
    """Smooth trending candles with realistic daily ranges."""
    out, price = [], start
    d0 = date(2026, 7, 1)
    for i in range(n):
        price *= 1 + drift + wiggle * math.sin(i * 1.7 + seed)
        hi, lo = price * (1 + wiggle), price * (1 - wiggle)
        out.append({"time": (d0 + timedelta(days=i)).isoformat(), "open": price, "high": hi, "low": lo, "close": price})
    return out


# ------------------------------------------------------------------ scoring

def test_score_is_deterministic_and_within_bounds():
    m = U["EURUSD"]
    c = series(drift=0.001, wiggle=0.003)
    meas = measure(c, "forex")
    a = scoring.score_market(m, meas, None, [], 0, {"headlines_matched": 0, "net_tone": 0})
    b = scoring.score_market(m, meas, None, [], 0, {"headlines_matched": 0, "net_tone": 0})
    assert a == b
    assert 0 <= a["total"] <= 100
    for k, v in a["components"].items():
        assert v["max"] == scoring.WEIGHTS[k]
        assert v["points"] is None or 0 <= v["points"] <= v["max"]


def test_macro_is_never_guessed_and_total_scales_over_measured_parts():
    meas = measure(series(), "stock")
    s = scoring.score_market(U["AAPL"], meas, None, [], 0, None)  # no news at all
    assert s["components"]["macro"]["points"] is None and "Not measured" in s["components"]["macro"]["why"]
    assert "sentiment" not in s["components"]  # no news → not measured either
    measured = [v for v in s["components"].values() if v["points"] is not None]
    assert s["coverage_pct"] == sum(v["max"] for v in measured) == 75
    assert s["total"] == round(sum(v["points"] for v in measured) / 75 * 100, 1)


def test_uptrend_gets_long_bias_and_strong_momentum():
    meas = measure(series(drift=0.006, wiggle=0.004), "stock")
    s = scoring.score_market(U["NVDA"], meas, None, [], 0, {"headlines_matched": 0, "net_tone": 0})
    assert s["bias"] == "long" and s["components"]["momentum"]["points"] >= 15


def test_events_and_meme_reduce_event_risk_points():
    meas = measure(series(), "crypto")
    ev = [{"title": "CPI", "currency": "USD", "time": NOW.isoformat(), "impact": "High"}] * 2
    clean_ = scoring.score_market(U["BTC-USD"], meas, None, [], 0, None)["components"]["event_risk"]["points"]
    risky = scoring.score_market(U["DOGE-USD"], meas, None, ev, 1, None)["components"]["event_risk"]["points"]
    assert clean_ == 10 and risky == 0


def test_sentiment_agreeing_vs_disagreeing():
    meas = measure(series(drift=0.005), "commodity")
    up = scoring.score_market(U["XAUUSD"], meas, None, [], 0, {"headlines_matched": 3, "net_tone": 3})
    down = scoring.score_market(U["XAUUSD"], meas, None, [], 0, {"headlines_matched": 3, "net_tone": -3})
    assert up["components"]["sentiment"]["points"] > 5 > down["components"]["sentiment"]["points"]


def test_trade_setup_levels_and_costs():
    meas = measure(series(drift=0.004, wiggle=0.005), "stock")
    st = scoring.trade_setup(U["AAPL"], meas, None, "long")
    last, atr = meas["last_close"], meas["last_close"] * meas["avg_daily_range_pct"] / 100
    assert math.isclose(st["stop_area"], last - 1.5 * atr, rel_tol=1e-5)
    assert math.isclose(st["target_area"], last + 3 * atr, rel_tol=1e-5)
    assert st["risk_reward_gross"] == 2.0 and st["risk_reward_after_costs"] < 2.0
    short = scoring.trade_setup(U["AAPL"], meas, None, "short")
    assert short["stop_area"] > last > short["target_area"]


def test_crypto_costs_use_measured_spread():
    assert scoring.round_trip_cost_pct(U["BTC-USD"], 0.02) == 0.82
    assert scoring.round_trip_cost_pct(U["EURUSD"], None) == 0.02


# ------------------------------------------------------------------ regimes

def test_regimes():
    up = series(drift=0.008, wiggle=0.004)
    assert scoring.regime(up, measure(up, "stock"), 0)["regime"] == "strong_bullish"
    down = series(drift=-0.008, wiggle=0.004)
    assert scoring.regime(down, measure(down, "stock"), 0)["regime"] == "strong_bearish"
    flat = series(drift=0.0, wiggle=0.004)
    assert scoring.regime(flat, measure(flat, "stock"), 0)["regime"] in ("sideways", "low_volatility", "high_volatility")
    assert scoring.regime(flat, measure(flat, "stock"), 2)["regime"] == "event_driven"
    assert scoring.regime(flat[:30], measure(flat[:30], "stock"), 0)["regime"] is None


def test_breakout():
    c = series(n=120, drift=0.0, wiggle=0.002)
    last = c[-1]["close"]
    for i in range(5):  # sudden big moves out of the range
        p = last * (1 + 0.03 * (i + 1))
        c.append({"time": (date.fromisoformat(c[-1]["time"]) + timedelta(days=1)).isoformat(), "open": p, "high": p * 1.02, "low": p * 0.98, "close": p})
    assert scoring.regime(c, measure(c, "stock"), 0)["regime"] == "breakout"


def test_calendar_week_vs_rolling():
    c = [{"time": f"2026-12-{d:02d}", "close": float(d)} for d in range(10, 20)]
    assert scoring.calendar_week_return(c, "2026-12-14") == round((19 / 13 - 1) * 100, 2)


# ------------------------------------------------------------------ calendar + schedule

def test_calendar_parsing_and_market_mapping():
    def h(req):
        if "nextweek" in req.url.path:
            return httpx.Response(404)
        return httpx.Response(200, json=[
            {"title": "CPI m/m", "country": "USD", "date": "2026-12-22T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
            {"title": "ECB Rate", "country": "EUR", "date": "2026-12-23T08:15:00-05:00", "impact": "High"},
            {"title": "Bank holiday", "country": "JPY", "date": "2026-12-23T00:00:00-05:00", "impact": "Holiday"}])
    db = SessionLocal()
    c = cal.get_events(db, httpx.MockTransport(h))
    assert c["events"][0]["time"] == "2026-12-22T13:30:00+00:00"  # converted to UTC
    assert [e["title"] for e in cal.events_for(U["EURUSD"], c["events"], NOW)] == ["CPI m/m", "ECB Rate"]
    assert [e["title"] for e in cal.events_for(U["XAUUSD"], c["events"], NOW)] == ["CPI m/m"]
    assert cal.events_for(U["USDJPY"], c["events"], NOW, impacts=("High",))[0]["currency"] == "USD"
    db.close()


def test_report_kind_by_users_local_day():
    sun_lagos = datetime(2026, 12, 20, 5, 0, tzinfo=timezone.utc)  # 06:00 Sunday in Lagos
    assert rep.kind_for_today("Africa/Lagos", sun_lagos) == "weekly"
    assert rep.week_start_for("Africa/Lagos", sun_lagos) == date(2026, 12, 21)
    assert rep.kind_for_today("Africa/Lagos", NOW) == "refresh"
    assert rep.kind_for_today("Africa/Lagos", NOW + timedelta(days=2)) == "daily"
    # Same UTC moment is still Saturday in Los Angeles: timezone matters
    assert rep.kind_for_today("America/Los_Angeles", sun_lagos) == "daily"


def test_mood_for_forex_pair_direction():
    r = market_mood(U["GBPUSD"], ["Sterling jumps after BoE surprise", "Dollar slides on weak jobs data"])
    assert r["net_tone"] == 2


# ------------------------------------------------------------------ the report

def fill_history(db, symbols, maker):
    for s in symbols:
        service._cache_put(db, "daily", s, {"candles": maker(s), "source": "test"})
    db.commit()


def test_full_report_has_all_sections_and_saves_scores(logged_in, monkeypatch):
    monkeypatch.setattr(cal, "get_events", lambda db, transport=None: {"events": [], "source": cal.SOURCE, "retrieved_at": NOW.isoformat()})
    monkeypatch.setattr(rep, "_headlines", lambda db: ([], "News: not configured"))
    db = SessionLocal()
    syms = [m["symbol"] for m in rep.scored_markets()]
    fill_history(db, syms, lambda s: series(drift=0.006 if s in ("NVDA", "SPY", "EURUSD") else 0.0005, wiggle=0.004, seed=hash(s) % 7))
    r = rep.build_report(db, "weekly", now=NOW)
    p = r.payload
    for section in ("overall_conditions", "best_categories", "momentum_increasing", "momentum_losing", "upcoming_events",
                    "news_summary", "social_sentiment", "scores", "top_opportunities", "markets_to_avoid", "research_priorities",
                    "risk_allocation", "conflicting_evidence", "sources", "confidence", "limitations"):
        assert section in p, section
    assert len(p["scores"]) == len(syms)  # whole universe scored, no brokers involved
    assert p["top_opportunities"], "trending markets should produce ideas"
    for idea in p["top_opportunities"]:
        for f in ("name", "instrument", "bias", "timeframe", "supporting_evidence", "entry_conditions", "invalidation",
                  "stop_area", "target_area", "expected_cost_pct", "risk_reward_after_costs", "data_timestamp", "confidence"):
            assert f in idea, f
        assert idea["score"] >= rep.OPPORTUNITY_THRESHOLD and idea["risk_reward_after_costs"] >= 1.5
        assert "risk engine" in idea["next_step"]
    assert any("Fundamental & macro" in x for x in p["limitations"])
    with engine.connect() as c:
        assert c.execute(text("select count(*) from market_scores")).scalar() == len(syms)
        assert c.execute(text("select count(*) from notifications where kind='report'")).scalar() == 1
    assert r.narrative and r.narrative_source == "template"
    db.close()


def test_no_opportunity_behaviour(logged_in, monkeypatch):
    monkeypatch.setattr(cal, "get_events", lambda db, transport=None: {"events": [], "source": cal.SOURCE})
    monkeypatch.setattr(rep, "_headlines", lambda db: ([], None))
    db = SessionLocal()
    fill_history(db, [m["symbol"] for m in rep.scored_markets()], lambda s: series(drift=0.0, wiggle=0.004, seed=hash(s) % 5))
    p = rep.build_report(db, "weekly", now=NOW).payload
    assert p["top_opportunities"] == []
    assert p["no_opportunity_message"] == rep.NO_OPPORTUNITY_TEXT
    assert p["risk_allocation"]["total_pct"] == 0
    db.close()


def test_invalidated_idea_is_flagged_and_notified(logged_in, monkeypatch):
    monkeypatch.setattr(cal, "get_events", lambda db, transport=None: {"events": [], "source": cal.SOURCE})
    monkeypatch.setattr(rep, "_headlines", lambda db: ([], None))
    db = SessionLocal()
    syms = [m["symbol"] for m in rep.scored_markets()]
    fill_history(db, syms, lambda s: series(drift=0.006 if s == "NVDA" else 0.0, wiggle=0.004))
    first = rep.build_report(db, "weekly", now=NOW).payload
    assert any(t["symbol"] == "NVDA" for t in first["top_opportunities"])
    crashed = series(drift=0.006, wiggle=0.004)
    crashed[-1] = {**crashed[-1], "close": crashed[-1]["close"] * 0.8, "low": crashed[-1]["close"] * 0.79}
    fill_history(db, ["NVDA"], lambda s: crashed)
    second = rep.build_report(db, "daily", now=NOW + timedelta(days=1)).payload
    assert any(i["symbol"] == "NVDA" for i in second["invalidated_ideas"])
    with engine.connect() as c:
        assert c.execute(text("select count(*) from notifications where kind='invalidated'")).scalar() == 1
    db.close()


def test_ai_narrative_used_when_available_and_falls_back_when_not(logged_in, monkeypatch):
    monkeypatch.setattr(cal, "get_events", lambda db, transport=None: {"events": [], "source": cal.SOURCE})
    monkeypatch.setattr(rep, "_headlines", lambda db: ([], None))

    class Good:
        def run(self, system, messages, tools, execute):
            assert "Use ONLY the numbers" in system
            from app.ai.providers import ChatResult
            return ChatResult("Calm week.", "gemini", "g")

    class Broken:
        def run(self, *a):
            raise RuntimeError("AI down")
    db = SessionLocal()
    fill_history(db, ["BTC-USD"], lambda s: series())
    assert rep.build_report(db, "manual", provider=Good(), now=NOW).narrative == "Calm week."
    r = rep.build_report(db, "manual", provider=Broken(), now=NOW)
    assert r.narrative_source == "template" and "markets scored" in r.narrative  # report still built
    db.close()


# ------------------------------------------------------------------ job, cron, pages

def test_warm_job_respects_free_limit(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "twelvedata_api_key", "k")
    calls = []
    slept = []

    def h(req):
        if req.url.host == "api.twelvedata.com":
            calls.append(req.url.params["symbol"])
            vals = [{"datetime": c["time"], "open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"]} for c in series()]
            return httpx.Response(200, json={"status": "ok", "values": vals})
        if req.url.host == "api.exchange.coinbase.com":
            return httpx.Response(200, json=[[1797000000 - i * 86400, 1, 2, 1.5, 1.6, 10] for i in range(100)])
        return httpx.Response(404)
    monkeypatch.setattr(service, "HTTP_TRANSPORT", httpx.MockTransport(h))

    def fake_sleep(sec):  # move to the next minute's budget instead of really waiting
        slept.append(sec)
        with engine.begin() as c:
            c.execute(text("DELETE FROM market_cache WHERE kind='budget'"))
    monkeypatch.setattr(jobs, "SLEEP", fake_sleep)
    db = SessionLocal()
    out = jobs.warm_histories(db, seconds=10_000)
    twelve_markets = [m for m in rep.scored_markets() if m["history_source"] == "twelvedata"]
    assert len(calls) == len(twelve_markets) and out["waiting"] == 0
    assert len(slept) == math.ceil(len(twelve_markets) / 8) - 1  # paused between each minute's 8
    db.close()


def test_cron_requires_secret(client, monkeypatch):
    assert client.get("/api/cron/intelligence").status_code == 401
    monkeypatch.setattr(get_settings(), "cron_secret", "s3cret")
    assert client.get("/api/cron/intelligence", headers={"authorization": "Bearer wrong"}).status_code == 401
    monkeypatch.setattr(jobs, "run", lambda db, seconds, force_build=False, provider=None, kind=None: {"built": False, "seconds": seconds})
    r = client.get("/api/cron/intelligence", headers={"authorization": "Bearer s3cret"})
    assert r.status_code == 200 and r.json()["seconds"] == 240


def test_outlook_pages_and_notifications(logged_in, monkeypatch):
    assert logged_in.get("/api/outlook/latest").json()["report"] is None
    monkeypatch.setattr(cal, "get_events", lambda db, transport=None: {"events": [], "source": cal.SOURCE})
    monkeypatch.setattr(rep, "_headlines", lambda db: ([], None))
    db = SessionLocal()
    fill_history(db, [m["symbol"] for m in rep.scored_markets()], lambda s: series(drift=0.005, wiggle=0.004))
    db.close()
    monkeypatch.setattr(jobs, "warm_histories", lambda db, seconds: {"ready": 1, "total": 1, "waiting": 0, "errors": {}})
    r = logged_in.post("/api/outlook/run").json()
    assert r["built"] is True
    again = logged_in.post("/api/outlook/run").json()
    assert again["built"] is False and "10 minutes" in again["message"]  # no spam rebuilds
    latest = logged_in.get("/api/outlook/latest").json()["report"]
    assert latest["kind"] == "manual" and latest["scores"]
    sym = latest["scores"][0]["symbol"]
    d = logged_in.get(f"/api/outlook/score/{sym}").json()
    assert d["components"]["macro"]["points"] is None and "measurements" in d["inputs"]
    n = logged_in.get("/api/notifications").json()
    assert n["unread"] >= 1
    assert logged_in.post("/api/notifications/read-all").status_code == 204
    assert logged_in.get("/api/notifications").json()["unread"] == 0
    dash = logged_in.get("/api/dashboard").json()
    assert dash["weekly_recommendation"]["available"] is True


def test_ai_tools_for_outlook(logged_in, monkeypatch):
    monkeypatch.setattr(cal, "get_events", lambda db, transport=None: {"events": [
        {"title": "NFP", "currency": "USD", "time": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(), "impact": "High"}],
        "source": cal.SOURCE})
    monkeypatch.setattr(rep, "_headlines", lambda db: ([], None))
    db = SessionLocal()
    user = db.query(User).first()
    ctx = ToolContext(db=db, user=user)
    assert run_tool(ctx, "get_weekly_outlook", {})["available"] is False
    fill_history(db, ["XAUUSD"], lambda s: series())
    rep.build_report(db, "manual")
    assert run_tool(ctx, "get_weekly_outlook", {})["kind"] == "manual"
    sc = run_tool(ctx, "get_market_score", {"market": "gold"})
    assert sc["market"] == "XAUUSD" and set(sc["components"]) >= {"momentum", "macro", "event_risk"}
    cal_ = run_tool(ctx, "get_economic_calendar", {"currency": "usd", "min_impact": "High"})
    assert cal_["events"][0]["title"] == "NFP"
    db.close()


def test_calendar_refetches_when_saved_week_is_over(monkeypatch):
    db = SessionLocal()
    past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    service._cache_put(db, "calendar", "ff", {"events": [{"title": "Old", "currency": "USD", "time": past, "impact": "High"}], "source": cal.SOURCE})
    db.commit()
    future = (datetime.now(timezone.utc) + timedelta(days=2)).astimezone(timezone(timedelta(hours=-5))).isoformat()
    h = lambda req: httpx.Response(404) if "nextweek" in req.url.path else httpx.Response(200, json=[
        {"title": "New CPI", "country": "USD", "date": future, "impact": "High"}])
    c = cal.get_events(db, httpx.MockTransport(h))
    assert [e["title"] for e in c["events"]] == ["New CPI"]
    db.close()


def test_report_warns_when_calendar_has_no_upcoming_events(logged_in, monkeypatch):
    monkeypatch.setattr(cal, "get_events", lambda db, transport=None: {"events": [], "source": cal.SOURCE})
    monkeypatch.setattr(rep, "_headlines", lambda db: ([], None))
    db = SessionLocal()
    fill_history(db, ["BTC-USD"], lambda s: series())
    p = rep.build_report(db, "manual").payload
    assert any("no upcoming events" in l for l in p["limitations"])
    db.close()


def test_scheduled_runs_build_only_one_report_a_morning(monkeypatch):
    """Both morning jobs can start at nearly the same time on Vercel's free plan; only the first builds."""
    monkeypatch.setattr(cal, "get_events", lambda db, transport=None: {"events": [], "source": cal.SOURCE})
    monkeypatch.setattr(rep, "_headlines", lambda db: ([], None))
    db = SessionLocal()
    fill_history(db, [m["symbol"] for m in rep.scored_markets()], lambda s: series(drift=0.005, wiggle=0.004))
    monkeypatch.setattr(jobs, "warm_histories", lambda db, seconds: {"ready": 1, "total": 1, "waiting": 0, "errors": {}})
    first = jobs.run(db, seconds=1)
    second = jobs.run(db, seconds=1, force_build=True)
    assert first["built"] is True and second["built"] is False and second["already_built"] is True
    assert db.scalar(select(func.count()).select_from(WeeklyReport)) == 1
    assert jobs.run(db, seconds=1, kind="manual")["built"] is True  # "Update now" still works
    db.close()
