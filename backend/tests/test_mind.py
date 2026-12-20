"""Market Mind: strategy library, market type detector, evidence engine, live choice, health checks, the three
new risk limits and the API. No real market data is used: prices are made up here, with a fixed seed."""
import random
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.db import SessionLocal, engine as db_engine
from app.mind import choose, evidence, health, library as L, live, regime, runner
from app.models import MindDecision, MindRun, PortfolioSnapshot, TradePosition, TradeProposal, User
from app.strategy import data, engine, indicators, rules as R
from app.trading import prices, risk, service as T, signals, tick
from tests.conftest import register

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # a Monday


@pytest.fixture(autouse=True)
def clean():
    yield
    with db_engine.begin() as c:
        c.execute(text("TRUNCATE connected_accounts, market_cache, backtest_runs, price_history CASCADE"))


# ------------------------------------------------------------------ made-up prices

def walk(seed: int, n: int = 5000, start=1.1, structured: bool = False, step_h: int = 4, end: datetime | None = None) -> list[dict]:
    """A random walk (structured=False: no edge exists) or trending blocks mixed with ranges (structured=True)."""
    rnd = random.Random(seed)
    p, out, drift, mode, anchor = start, [], 0.0, "trend", start
    t0 = (end or NOW) - timedelta(hours=step_h * n)
    for i in range(n):
        if structured and i % 400 == 0:
            mode, drift, anchor = rnd.choice(["trend", "range"]), rnd.choice([0.0006, -0.0006]), p
        vol = 0.003 if structured else (0.004 if (i // 700) % 2 else 0.002)
        if structured and mode == "range":
            c = p * (1 + 0.08 * (anchor - p) / p + rnd.gauss(0, vol))
        else:
            c = p * (1 + (drift if structured else 0.0) + rnd.gauss(0, vol))
        h, lo = max(p, c) * (1 + abs(rnd.gauss(0, vol / 2))), min(p, c) * (1 - abs(rnd.gauss(0, vol / 2)))
        out.append({"time": (t0 + timedelta(hours=step_h * i)).strftime("%Y-%m-%dT%H:%M:%SZ"), "open": p, "high": h, "low": lo, "close": c})
        p = c
    return out


SETUP = engine.Setup(start_money=300, risk_pct=0.25, spread_pct=0.02, fee_pct=0, slippage_pct=0.005, overnight_pct=0,
                     min_kind="money", min_value=0, pip=0.0001, max_leverage=1000)


def lib(symbol="EURUSD"):
    return evidence.library_for(symbol, [{"key": t.key, "name": t.name, "family": t.family, "version": t.version, "rules": t.rules}
                                         for t in L.BUILT_IN])


# ------------------------------------------------------------------ 1. library and building blocks

def test_library_has_ten_kinds_all_valid_with_three_settings_each():
    assert L.check_all() == []
    assert len(L.BUILT_IN) == 10 and len({t.family for t in L.BUILT_IN}) == 10
    for s in lib():
        assert len(s["configs"]) == 3 and s["configs"][0]["label"] == "as written"
        for c in s["configs"]:
            assert R.validate(c["rules"]) == c["rules"]
            assert c["rules"]["target"]["type"] == "r_multiple" and c["rules"]["target"]["value"] >= 2  # risk engine needs ≥ 1.5× after costs


def test_buy_only_markets_get_buy_only_strategies():
    assert evidence.long_only("BTC-USD") and not evidence.long_only("EURUSD") and not evidence.long_only("XAUUSD")
    for s in lib("BTC-USD"):
        for c in s["configs"]:
            assert c["rules"]["direction"] == "long" and c["rules"]["entry_short"] is None


@pytest.mark.parametrize("key", [("plus_di", 14), ("minus_di", 14), ("bb_width", 20, 2.0), ("atr_pct", 14), ("roc", 10),
                                 ("range_pos", 20), ("zscore", 20), ("atr_rank", 14, 100), ("bbw_rank", 20, 120)])
def test_new_building_blocks_never_peek_ahead(key):
    cs = walk(3, 600)
    full = indicators.Book(cs).series(key)
    part = indicators.Book(cs[:400]).series(key)
    assert part == full[:400]
    vals = [v for v in full if v is not None]
    assert vals
    if key[0] in ("range_pos", "atr_rank", "bbw_rank"):
        assert 0 <= min(vals) and max(vals) <= 100


def test_new_building_blocks_are_usable_in_lab_rules():
    r = R.validate({"direction": "long", "entry_long": {"all": [{"left": {"ind": "bbw_rank"}, "op": "lt", "right": {"value": 20}},
                                                                 {"left": {"ind": "zscore", "period": 20}, "op": "lt", "right": {"value": -2}}]},
                    "stop": {"type": "atr"}, "target": {"type": "r_multiple", "value": 2}})
    assert r["entry_long"]["all"][0]["left"] == {"ind": "bbw_rank", "period": 20, "lookback": 120, "shift": 0}
    assert R.warmup(r) >= 140
    assert "squeeze rank" in R.describe(r)["buy_when"][0]


# ------------------------------------------------------------------ 2. market type detector

def test_detector_never_peeks_ahead():
    cs = walk(5, 1500, structured=True)
    assert regime.label_history(indicators.Book(cs[:900])) == regime.label_history(indicators.Book(cs))[:900]


def test_detector_reads_obvious_markets():
    def rising(n=400):
        p, out = 1.0, []
        for i in range(n):
            c = p * 1.002 + (0.0004 if i % 3 else -0.0003)
            out.append({"time": (NOW - timedelta(hours=4 * (n - i))).strftime("%Y-%m-%dT%H:%M:%SZ"), "open": p, "high": max(p, c) * 1.0005,
                        "low": min(p, c) * 0.9995, "close": c})
            p = c
        return out
    up = rising()
    r = regime.Detector(indicators.Book(up)).at(len(up) - 1, detail=True)
    assert r["regime"] in ("strong_bullish", "reversal_potential") and r["direction"] == "up"
    down = [{**c, "open": 2 - c["open"], "close": 2 - c["close"], "high": 2 - c["low"], "low": 2 - c["high"]} for c in up]
    assert regime.Detector(indicators.Book(down)).at(len(down) - 1)["regime"] in ("strong_bearish", "reversal_potential")
    shock = [dict(c) for c in walk(8, 400)]
    last = shock[-1]
    shock[-1] = {**last, "high": last["open"] * 1.06, "close": last["open"] * 1.05}
    assert regime.Detector(indicators.Book(shock)).at(len(shock) - 1)["regime"] == "abnormal"
    assert regime.Detector(indicators.Book(walk(9, 100))).at(99)["regime"] is None  # not enough history


def test_confidence_is_low_when_two_types_are_close():
    assert regime.Detector.scores  # the formula is plain code
    det = regime.Detector(indicators.Book(walk(11, 1200)))
    readings = [det.at(i, detail=True) for i in range(300, 1200, 7)]
    for r in readings:
        if r["regime"] == regime.UNCLEAR:
            assert r["confidence"] == 0 and r["top_score"] < regime.MIN_SCORE
        else:
            assert 0 < r["confidence"] <= 1 and r["scores"][r["regime"]] == r["top_score"]


# ------------------------------------------------------------------ 3. evidence engine

def test_signal_outcomes_match_the_lab_engine():
    b = indicators.Book(walk(4, 2000))
    rules = lib()[0]["configs"][0]["rules"]
    first = R.warmup(rules) + 1
    sim = engine.simulate(b, rules, SETUP, start=first)["trades"]
    outs = evidence.signal_outcomes(b, rules, SETUP, first)
    assert sim and outs
    # the first trade can't be affected by an earlier one, so both must agree exactly
    assert outs[0]["i"] == sim[0]["i"] and outs[0]["exit_i"] == sim[0]["exit_i"]
    assert outs[0]["net_r"] == pytest.approx(sim[0]["net_r"])
    # every simulated trade is one of the signal outcomes
    by_i = {o["i"]: o for o in outs}
    for t in sim[:-1]:
        assert by_i[t["i"]]["net_r"] == pytest.approx(t["net_r"])


def test_choice_rules():
    good = [1.5, -1, 2, -1, 1.8, 1.2, -1, 2, 1.6, -1] * 3
    ok, why = choose.judge(choose.stats(good))
    assert ok and "after costs" in why[0]
    assert not choose.judge(choose.stats(good[:10]))[0]  # too few
    noisy = [2, -1] * 12
    assert not choose.judge(choose.stats(noisy))[0] or choose.stats(noisy)["lower_r"] > 0
    fading = good + [-1] * 10
    ok, why = choose.judge(choose.stats(fading))
    assert not ok and any("Losing lately" in w or "luck" in w for w in why)
    assert choose.size_factor(0.1) == 0 and choose.size_factor(0.4) == 0.5 and choose.size_factor(0.9) == 1


def test_choice_table_only_uses_trades_finished_before_the_cutoff():
    ts = [{"i": k * 6, "exit_i": k * 6 + 5, "regime": "ranging", "net_r": 1.5 if k % 3 else -1.0, "cost_r": 0.05} for k in range(50)]
    later = [{"i": i, "exit_i": i + 5, "regime": "ranging", "net_r": -1.0, "cost_r": 0.05} for i in range(300, 900, 6)]
    before = choose.table({"a#0": ts}, ["ranging"], cutoff=305)
    after = choose.table({"a#0": ts + later}, ["ranging"], cutoff=305)
    assert before == after and before["ranging"]["pick"] == "a#0"
    assert choose.table({"a#0": ts + later}, ["ranging"])["ranging"]["pick"] is None


def test_pure_noise_is_never_called_proven():
    """On random walks there is no edge to find. Market Mind must not claim one, and must not allow live trading."""
    codes = []
    for seed in range(100, 108):
        r = evidence.study(indicators.Book(walk(seed)), "EURUSD", SETUP, lib(), 0.25, 300)
        codes.append(r["verdict"]["code"])
        assert r["live_allowed"] is False
        assert r["model"]["abnormal"]["pick"] is None and r["model"]["unclear"]["pick"] is None
    assert "proven" not in codes


def test_structured_market_gets_sensible_choices_and_a_fair_comparison():
    r = evidence.study(indicators.Book(walk(7, structured=True)), "EURUSD", SETUP, lib(), 0.25, 300)
    picks = {reg: c["pick"] for reg, c in r["model"].items() if c["pick"]}
    assert picks, "some strategy should qualify on a market with real trends and ranges"
    trendy = {"trend", "momentum", "breakout", "pullback", "price_action"}
    fam = {t.key: t.family for t in L.BUILT_IN}
    for reg in ("strong_bullish", "strong_bearish"):
        if picks.get(reg):
            assert fam[picks[reg].split("#")[0]] in trendy | {"support_resistance", "reversal"}
    assert {b["key"] for b in r["baselines"]} == {"fair_rival", "buy_hold", "no_trade"}
    assert len(r["by_strategy"]) == 10 and len(r["pieces"]) == evidence.WF_TESTED
    assert [c["label"] for c in r["verdict"]["checks"]][-1].startswith("Beat the best single strategy")
    assert r["adaptive"]["trades"] == sum(p["trades"] for p in r["pieces"])
    assert r["live_allowed"] == (r["verdict"]["code"] == "proven")


# ------------------------------------------------------------------ 4. risk engine additions

def base_input(**kw):
    d = dict(symbol="EURUSD", asset_class="forex", side="buy", entry=1.1, stop=1.095, target=1.11, risk_pct=0.25,
             round_trip_cost_pct=0.03, provider="paper", money="paper", access_mode="paper", live_unlocked=False,
             account_connected=True, account_data_fresh=True, currency="USD", equity=10_000.0, mode="paper",
             quote_age_minutes=1.0, max_positions=2)
    d.update(kw)
    return risk.RiskInput(**d)


def test_old_behaviour_unchanged_by_default():
    r = risk.check(base_input())
    assert r["passed"] and r["size"]["risk_amount"] == 25.0


def test_drawdown_stop():
    assert risk.check(base_input(peak_equity=10_400, max_drawdown_pct=5))["passed"]
    r = risk.check(base_input(peak_equity=10_600, max_drawdown_pct=5))
    assert not r["passed"] and r["failed"] == ["Drop from the account's peak is under 5%"]


def test_losing_streak_pause():
    assert risk.check(base_input(max_losing_streak=3, losing_streak=2, streak_pause_left_hours=0))["passed"]
    r = risk.check(base_input(max_losing_streak=3, losing_streak=3, streak_pause_left_hours=5))
    assert not r["passed"] and "paused" in [c for c in r["checks"] if c["key"] == "losing_streak"][0]["detail"]
    assert risk.check(base_input(max_losing_streak=3, losing_streak=3, streak_pause_left_hours=0))["passed"]  # pause over


def test_open_risk_limit_lowers_then_blocks():
    r = risk.check(base_input(max_open_risk_pct=0.5, open_risk_money=40))
    assert r["passed"] and r["size"]["risk_amount"] == 10.0 and any("all open trades" in n for n in r["notes"])
    r = risk.check(base_input(max_open_risk_pct=0.5, open_risk_money=50))
    assert not r["passed"] and "All open trades together risk at most 0.5%" in r["failed"]


def test_protections_tighten_freely_loosen_with_password(logged_in):
    body = {"max_drawdown_pct": 4, "max_losing_streak": 2, "losing_streak_pause_hours": 48, "max_open_risk_pct": 0.5}
    assert logged_in.patch("/api/trading/protections", json=body).status_code == 200
    looser = {**body, "max_drawdown_pct": 10}
    assert logged_in.patch("/api/trading/protections", json=looser).status_code == 403
    r = logged_in.patch("/api/trading/protections", json={**looser, "password": "StrongPass123"})
    assert r.status_code == 200 and r.json()["max_drawdown_pct"] == 10
    assert logged_in.patch("/api/trading/protections", json={**body, "max_drawdown_pct": 0.5}).status_code == 422


# ------------------------------------------------------------------ 5. API: studies

def seed_prices(symbol="BTC-USD", tf="4h", seed=21, structured=False, start=40_000.0):
    cs = walk(seed, 3000, start=start, structured=structured, end=datetime.now(timezone.utc) - timedelta(hours=8))
    with SessionLocal() as db:
        data.save(db, symbol, tf, [{**c, "t": datetime.fromisoformat(c["time"].replace("Z", "+00:00"))} for c in cs])
        data._mark(db, symbol, tf, "test")
        db.commit()
    return cs


def run_to_end(c, run_id):
    for _ in range(10):
        r = c.post(f"/api/mind/runs/{run_id}/process").json()
        if r["status"] in ("done", "failed"):
            return r
    raise AssertionError("study didn't finish")


def test_study_end_to_end_and_rules(logged_in, client):
    seed_prices()
    st = logged_in.get("/api/mind/status").json()
    assert len(st["library"]) == 10 and st["rules"]["min_trades"] == choose.MIN_TRADES
    r = logged_in.post("/api/mind/runs", json={"symbol": "BTC-USD", "timeframe": "4h"})
    assert r.status_code == 201, r.text
    done = run_to_end(logged_in, r.json()["id"])
    assert done["status"] == "done", done
    full = logged_in.get(f"/api/mind/runs/{done['id']}").json()
    res = full["results"]
    assert res["verdict"]["code"] in evidence.VERDICTS and len(res["matrix"]) == 10
    assert all(cfg["rules"]["direction"] == "long" for s in evidence.library_for("BTC-USD", [{"key": t.key, "name": t.name,
               "family": t.family, "version": 1, "rules": t.rules} for t in L.BUILT_IN]) for cfg in s["configs"])
    assert full["live_allowed"] == (res["verdict"]["code"] == "proven")
    # updated at most about once a day
    assert logged_in.post("/api/mind/runs", json={"symbol": "BTC-USD", "timeframe": "4h"}).status_code == 409
    # studies are kept, and only proven ones may allow live ideas
    with SessionLocal() as db:
        run = db.get(MindRun, uuid.UUID(done["id"]))
        with pytest.raises(DBAPIError):
            db.delete(run)
            db.flush()
        db.rollback()
        run = db.get(MindRun, uuid.UUID(done["id"]))
        run.verdict, run.live_allowed = "no_edge", True
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
    # someone else can't see it
    register(client, email="other@example.com")
    client.post("/api/auth/login", json={"email": "other@example.com", "password": "StrongPass123"})
    assert client.get(f"/api/mind/runs/{done['id']}").status_code == 404


def test_unknown_market_and_timeframe_refused(logged_in):
    assert logged_in.post("/api/mind/runs", json={"symbol": "NOPE", "timeframe": "4h"}).status_code == 422
    assert logged_in.post("/api/mind/runs", json={"symbol": "BTC-USD", "timeframe": "15m"}).status_code == 422


# ------------------------------------------------------------------ 6. live choice

@pytest.fixture
def market(monkeypatch):
    m = {"prices": {"EURUSD": 1.1, "BTC-USD": 50_000.0}, "events": []}

    def fq(db, symbol, now=None):
        p = m["prices"].get(symbol)
        return {"price": p, "age_minutes": 0.5, "market_open": True, "source": "fake", "problem": None if p else "No price."}
    monkeypatch.setattr(prices, "fresh_quote", fq)
    monkeypatch.setattr(T, "events_soon", lambda db, mk, now: ([], None))
    monkeypatch.setattr(live, "news_now", lambda db, s, now: list(m["events"]))
    monkeypatch.setattr(T, "utcnow", lambda: NOW)
    return m


def me(db) -> User:
    return db.scalar(select(User).where(User.email == "ilias@example.com"))


def paper(c) -> str:
    r = c.post("/api/connections", json={"provider": "paper", "label": "Practice"})
    return r.json()["account"]["id"]


def fake_study(verdict="proven", pick="trend_ema#0", reg="strong_bullish", age=timedelta(days=1)):
    with SessionLocal() as db:
        u = me(db)
        templates = [{"key": t.key, "name": t.name, "family": t.family, "version": t.version, "rules": t.rules} for t in L.BUILT_IN]
        cand = {"key": pick, "name": "Trend following (as written)", "ok": True, "reasons": ["Strong evidence."], "suitability": 70.0,
                "stats": {"trades": 40, "mean_r": 0.4, "profit_factor": 1.8}}
        model = {r: {"pick": pick if r == reg else None, "candidates": [cand] if r == reg else [], "with_trades": 1} for r in regime.TYPES}
        run = MindRun(user_id=u.id, symbol="EURUSD", timeframe="4h", settings={"library": templates, "risk_pct": 0.25, "start_money": 300},
                      status="done", progress=100, meta={}, results={"model": model, "adaptive": {"mean_r": 0.3}, "library": [],
                                                                      "regime_share": {"strong_bullish": 50, "ranging": 50},
                                                                      "regime_recent": {"strong_bullish": 50, "ranging": 50}},
                      verdict=verdict, live_allowed=verdict == "proven", finished_at=NOW - age)
        db.add(run)
        db.commit()
        return str(run.id)


def fake_reading(monkeypatch, reg="strong_bullish", conf=0.8):
    def at(self, i, detail=False):
        return {"regime": reg, "confidence": conf, "label": regime.LABELS[reg], "direction": "up", "volatility": "normal",
                "scores": {reg: 0.8}, "reason": "test", "runner_up": "weak_trend", "top_score": 0.8}
    monkeypatch.setattr(regime.Detector, "at", at)


def fake_signal(monkeypatch, entry="buy"):
    candles = walk(31, 420, end=NOW - timedelta(hours=4))
    monkeypatch.setattr(signals, "recent_candles", lambda db, s, tf, need, now=None: candles)
    real = signals.signal

    def sig(rules, cs):
        out = real(rules, cs)
        out["entry"] = entry
        return out
    monkeypatch.setattr(signals, "signal", sig)
    return candles


def switch_on(c, acct):
    r = c.post("/api/mind/activations", json={"account_id": acct, "symbol": "EURUSD", "timeframe": "4h"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def decisions(c):
    return c.get("/api/mind/decisions").json()


def test_no_trade_without_a_proven_study(logged_in, market, monkeypatch):
    acct = paper(logged_in)
    logged_in.patch("/api/settings", json={"operating_mode": "autonomous"})
    fake_study(verdict="not_better")
    fake_reading(monkeypatch)
    fake_signal(monkeypatch)
    switch_on(logged_in, acct)
    with SessionLocal() as db:
        assert tick.run(db, None, now=NOW)["mind"] == 1
        assert db.scalar(select(text("count(*)")).select_from(TradeProposal)) == 0
    d = decisions(logged_in)[0]
    assert d["decision"] == "no_trade" and "did not prove an edge" in d["summary"] and "would have used" in d["summary"]


def test_proven_study_makes_an_idea_that_goes_through_the_risk_engine(logged_in, market, monkeypatch):
    acct = paper(logged_in)
    logged_in.patch("/api/settings", json={"operating_mode": "autonomous"})
    run_id = fake_study()
    fake_reading(monkeypatch, conf=0.8)
    fake_signal(monkeypatch)
    switch_on(logged_in, acct)
    with SessionLocal() as db:
        tick.run(db, None, now=NOW)
        p = db.scalar(select(TradeProposal))
        assert p.source == "mind" and p.risk_pct == 0.25 and p.decided_by == "autonomous"
        assert p.risk_check["passed"] and any(c["key"] == "open_risk" for c in p.risk_check["checks"])
        d = db.scalar(select(MindDecision))
        assert d.decision == "idea" and str(d.run_id) == run_id and d.config_key == "trend_ema#0" and d.proposal_id == p.id
        # the same candle never makes a second idea; the next round holds the open trade
        tick.run(db, None, now=NOW + timedelta(minutes=5))
        assert db.scalar(select(text("count(*)")).select_from(TradeProposal)) == 1
        # decisions can't be changed
        d = db.scalar(select(MindDecision))
        d.summary = "changed"
        with pytest.raises(DBAPIError):
            db.flush()
        db.rollback()


def test_fairly_sure_reading_uses_half_risk_and_unclear_or_news_means_no_trade(logged_in, market, monkeypatch):
    acct = paper(logged_in)
    logged_in.patch("/api/settings", json={"operating_mode": "approval"})
    fake_study()
    fake_reading(monkeypatch, conf=0.4)
    fake_signal(monkeypatch)
    switch_on(logged_in, acct)
    with SessionLocal() as db:
        tick.run(db, None, now=NOW)
        p = db.scalar(select(TradeProposal))
        assert p.risk_pct == 0.125 and p.status == "waiting" and p.decided_by is None  # approval mode waits for the tap
    with SessionLocal() as db:
        u = me(db)
        cs = signals.recent_candles(db, "EURUSD", "4h", 420)
        market["events"] = ["USD Non-Farm Payrolls at 13:30 UTC"]
        out = live.assess(db, u, "EURUSD", "4h", cs, NOW)
        assert out["regime"] == "abnormal" and out["decision"] == "no_trade" and "news" in out["decision_text"]
        market["events"] = []
    fake_reading(monkeypatch, reg=regime.UNCLEAR, conf=0.0)
    with SessionLocal() as db:
        out = live.assess(db, me(db), "EURUSD", "4h", signals.recent_candles(db, "EURUSD", "4h", 420), NOW)
        assert out["decision"] == "no_trade" and "unclear" in out["decision_text"]


def test_no_strategy_for_this_market_type_and_old_study(logged_in, market, monkeypatch):
    paper(logged_in)
    fake_study(reg="ranging")
    fake_reading(monkeypatch, reg="strong_bullish")
    cs = fake_signal(monkeypatch)
    with SessionLocal() as db:
        out = live.assess(db, me(db), "EURUSD", "4h", cs, NOW)
        assert out["decision"] == "no_trade" and "no strategy has a proven edge" in out["decision_text"]
        old = db.scalar(select(MindRun))
        assert live.usable(old, NOW + timedelta(days=40))[0] is False


def test_switch_on_rules(logged_in, market, monkeypatch):
    acct = paper(logged_in)
    r = logged_in.post("/api/mind/activations", json={"account_id": acct, "symbol": "NOPE", "timeframe": "4h"})
    assert r.status_code == 400
    switch_on(logged_in, acct)
    assert logged_in.post("/api/mind/activations", json={"account_id": acct, "symbol": "EURUSD", "timeframe": "4h"}).status_code == 400
    act = logged_in.get("/api/mind/status").json()["activations"][0]
    assert logged_in.delete(f"/api/mind/activations/{act['id']}").status_code == 200
    assert logged_in.get("/api/mind/status").json()["activations"] == []


def test_open_trade_is_held_and_market_type_changes_are_noted(logged_in, market, monkeypatch):
    acct = paper(logged_in)
    logged_in.patch("/api/settings", json={"operating_mode": "autonomous"})
    fake_study()
    fake_reading(monkeypatch)
    fake_signal(monkeypatch)
    switch_on(logged_in, acct)
    with SessionLocal() as db:
        tick.run(db, None, now=NOW)
    fake_reading(monkeypatch, reg="ranging")
    later = walk(31, 421, end=NOW)
    monkeypatch.setattr(signals, "recent_candles", lambda db, s, tf, need, now=None: later)
    with SessionLocal() as db:
        tick.run(db, None, now=NOW + timedelta(hours=4, minutes=5))
    d = decisions(logged_in)[0]
    assert d["decision"] == "holding" and "changed" in d["summary"]


# ------------------------------------------------------------------ 7. health

def test_health_flags_lost_edges_old_studies_and_drift(logged_in):
    fake_study(pick="trend_ema#0", reg="strong_bullish", age=timedelta(days=20))
    fake_study(pick="range_rsi#0", reg="ranging", age=timedelta(days=16))
    with SessionLocal() as db:
        u = me(db)
        newest = db.scalars(select(MindRun).order_by(MindRun.finished_at.desc())).first()
        newest.results = {**newest.results, "regime_recent": {"strong_bearish": 90, "ranging": 10}}
        db.commit()
        h = health.market_health(db, u.id, "EURUSD", "4h", NOW)
    kinds = {c["kind"] for c in h["changes"]}
    assert kinds == {"lost", "new"}
    assert h["drift_psi"] > health.DRIFT_WARN and h["status"] == "warn"
    assert any("days old" in f["text"] for f in h["flags"])
    rep = logged_in.get("/api/mind/health").json()
    assert rep["markets"][0]["symbol"] == "EURUSD"


# ------------------------------------------------------------------ 8. AI tool

def test_ai_tool_reads_the_saved_study_only(logged_in):
    from app.ai.tools import TOOLS_BY_NAME, ToolContext, run_tool
    assert TOOLS_BY_NAME["get_market_mind"].permission == "read"
    with SessionLocal() as db:
        u = me(db)
        empty = run_tool(ToolContext(db=db, user=u), "get_market_mind", {"market": "EURUSD"})
        assert empty["data_available"] is False
    fake_study()
    with SessionLocal() as db:
        out = run_tool(ToolContext(db=db, user=me(db)), "get_market_mind", {"market": "eur/usd", "timeframe": "4h"})
        assert out["market"] == "EURUSD" and out["may_suggest_trades"] is True
        assert out["choice_by_market_type"]["Sideways range"]["chosen"] == "NO TRADE"


def test_page_reading_refreshes_when_a_new_study_finishes(logged_in, market, monkeypatch):
    fake_reading(monkeypatch)
    fake_signal(monkeypatch)
    with SessionLocal() as db:
        first = live.now_cached(db, me(db), "EURUSD", "4h", now=NOW)
        db.commit()
    assert first["study"] is None and first["cached"] is False
    with SessionLocal() as db:
        again = live.now_cached(db, me(db), "EURUSD", "4h", now=NOW)
    assert again["cached"] is True
    run_id = fake_study(verdict="not_better")
    with SessionLocal() as db:
        after = live.now_cached(db, me(db), "EURUSD", "4h", now=NOW)
    assert after["cached"] is False and after["study"]["id"] == run_id
    assert "did not prove an edge" in after["decision_text"]


def test_study_made_the_old_way_can_be_redone_at_once(logged_in, market):
    def add(settings):
        with SessionLocal() as db:
            db.add(MindRun(user_id=me(db).id, symbol="BTC-USD", timeframe="1day", settings=settings, status="done", progress=100,
                           meta={}, results={}, verdict="no_edge", live_allowed=False, finished_at=datetime.now(timezone.utc) - timedelta(hours=1)))
            db.commit()
    add({"method": runner.METHOD_VERSION})
    assert logged_in.post("/api/mind/runs", json={"symbol": "BTC-USD", "timeframe": "1day"}).status_code == 409
    add({})  # newest study made before the method changed
    r = logged_in.post("/api/mind/runs", json={"symbol": "BTC-USD", "timeframe": "1day"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        assert db.get(MindRun, uuid.UUID(r.json()["id"])).settings["method"] == runner.METHOD_VERSION


def test_weekend_break_candles_are_left_out_for_markets_that_close():
    from app.strategy import data as D
    utc = timezone.utc
    fri_21, fri_22 = datetime(2026, 12, 18, 21, tzinfo=utc), datetime(2026, 12, 18, 22, tzinfo=utc)
    sat, sun_12, sun_20, mon = (datetime(2026, 12, 19, 8, tzinfo=utc), datetime(2026, 12, 20, 12, tzinfo=utc),
                                datetime(2026, 12, 20, 20, tzinfo=utc), datetime(2026, 12, 21, 0, tzinfo=utc))
    assert not D.in_weekend_break(fri_21, "1h") and D.in_weekend_break(fri_22, "1h")
    assert D.in_weekend_break(sat, "4h") and D.in_weekend_break(sun_12, "4h")
    assert not D.in_weekend_break(sun_20, "4h")          # holds the Sunday open
    assert D.in_weekend_break(sun_20, "1h")              # 20:00 to 21:00 is still closed
    assert not D.in_weekend_break(mon, "1day") and D.in_weekend_break(sat, "1day")
    candles = [{"t": t, "close": 1.0} for t in (fri_21, sat, sun_12, sun_20, mon)]
    assert [c["t"] for c in D.drop_weekend(candles, "EURUSD", "4h")] == [fri_21, sun_20, mon]
    assert len(D.drop_weekend(candles, "BTC-USD", "4h")) == 5     # crypto trades all weekend
    timed = [{"time": c["t"].isoformat(), "close": 1.0} for c in candles]
    assert len(D.drop_weekend(timed, "XAUUSD", "4h")) == 3


def test_few_lucky_trades_never_score_high():
    four_wins = choose.stats([1.8, 1.9, 1.7, 1.9])
    many = choose.stats([2.0 if k % 2 else -0.9 for k in range(60)])
    assert choose.suitability(four_wins) <= 15
    assert choose.suitability(many) > choose.suitability(four_wins)
