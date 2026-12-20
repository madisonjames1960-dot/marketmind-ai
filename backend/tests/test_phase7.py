"""Phase 7: risk engine, trade ideas, approvals, paper / exchange / MT5 execution with broker-held stops,
reconciliation, loss limits, emergency stop, real-money unlock, journal, strategy signals, AI tools and isolation.
Phase 8: prediction tracking, calibration and strategy health."""
import ast
import base64
import copy
import inspect
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from nacl.public import PrivateKey
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.ai.tools import TOOLS, ToolContext, run_tool
from app.brokers import gateway as gw_client
from app.core.config import get_settings
from app.core.db import SessionLocal, engine as db_engine
from app.models import (AcademySource, BacktestRun, ConnectedAccount, JournalEntry, PredictionRecord, StrategyActivation,
                        StrategyRules, StrategySpec, TradePosition, TradeProposal, User, UserSettings)
from app.risk import engine
from app.strategy import engine as SE, indicators
from app.trading import prices, service as T
from tests.conftest import register

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "gateway"))
SK = PrivateKey.generate()
SECRET = "z" * 48
os.environ["GATEWAY_PRIVATE_KEY"] = base64.b64encode(bytes(SK)).decode()
os.environ["GATEWAY_SECRET"] = SECRET
from mmgw import main as gw_main, trade as gw_trade  # noqa: E402

PRICES = {}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    PRICES.clear()
    PRICES.update({"BTC-USD": 60000.0, "ETH-USD": 3000.0, "EURUSD": 1.1000, "XAUUSD": 2000.0, "USDJPY": 150.0})
    monkeypatch.setattr(prices, "price_now", lambda db, s: PRICES.get(s))
    monkeypatch.setattr(T, "_event_soon", lambda db, s: None)
    yield
    with db_engine.begin() as c:
        c.execute(text("TRUNCATE connected_accounts, prediction_records, market_cache CASCADE"))


@pytest.fixture
def gw(monkeypatch):
    monkeypatch.setenv("GATEWAY_PRIVATE_KEY", base64.b64encode(bytes(SK)).decode())
    monkeypatch.setenv("GATEWAY_SECRET", SECRET)
    s = get_settings()
    monkeypatch.setattr(s, "gateway_url", "https://gw.test")
    monkeypatch.setattr(s, "gateway_secret", SECRET)
    monkeypatch.setattr(s, "gateway_public_key", base64.b64encode(bytes(SK.public_key)).decode())
    gc = TestClient(gw_main.app)
    monkeypatch.setattr(gw_client.httpx, "post", lambda url, content, headers, timeout: gc.post(url.replace("https://gw.test", ""), content=content, headers=headers))
    state = {"read": None, "orders": [], "order_result": None, "order_error": None}

    def reader(creds, env, include_trades=True):
        return copy.deepcopy(state["read"])

    def run(provider, environment, creds, order):
        state["orders"].append((provider, environment, order))
        if state["order_error"]:
            raise state["order_error"]
        if order["action"] == "close":
            return {"closed_qty": order.get("quantity", 1), "exit_price": PRICES["BTC-USD"]}
        return copy.deepcopy(state["order_result"]) or {"filled_qty": order["quantity"], "fill_price": order["ref_price"],
                                                        "broker_order_id": "B1", "stop_verified": True, "stop_price": order["stop_loss"]}
    for p in ("binance", "bybit", "okx"):
        monkeypatch.setitem(gw_main.READERS, p, reader)
    monkeypatch.setattr(gw_trade, "run", run)
    return state


def read_data(equity=1000.0, trade=True, positions=None):
    return {"account_ref": 42424242, "currency": "USDT", "permissions": {"read": True, "trade": trade, "withdraw": False},
            "equity": equity, "available": equity, "margin_used": 0.0, "unrealized_pl": 0.0,
            "balances": [{"asset": "USDT", "free": equity, "locked": 0, "value": equity, "wallet": "futures"}],
            "positions": positions or [], "open_orders": [], "trades": [], "sections_failed": []}


def set_mode(c, mode):
    r = c.patch("/api/settings", json={"operating_mode": mode})
    assert r.status_code == 200, r.text


def paper(c, balance=None) -> str:
    aid = c.post("/api/connections", json={"provider": "paper", "label": "Practice"}).json()["account"]["id"]
    if balance:
        c.post(f"/api/connections/{aid}/paper-reset", json={"balance": balance})
    return aid


def idea(c, aid, symbol="BTC-USD", side="buy", stop=59000.0, target=62000.0, risk=None):
    body = {"account_id": aid, "symbol": symbol, "side": side, "stop_loss": stop, "take_profit": target}
    if risk:
        body["risk_pct"] = risk
    r = c.post("/api/trading/proposals", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def failed(p):
    return [c["key"] for c in p["risk_check"]["checks"] if not c["passed"]]


# ---------------------------------------------------------------- the engine itself

def test_risk_engine_self_test_and_no_ai_imports():
    assert all(t["passed"] for t in engine.self_test()) and len(engine.self_test()) >= 16
    tree = ast.parse(inspect.getsource(engine))
    mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
           {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m.startswith(("app.ai", "app.academy", "httpx", "openai", "anthropic")) or "gemini" in m for m in mods)


def test_no_ai_tool_can_approve_send_or_close():
    names = {t.name for t in TOOLS}
    assert not any(w in n for n in names for w in ("approve", "execute", "send_order", "close_position", "enable_live"))
    assert all(t.permission != "trading" for t in TOOLS)


# ---------------------------------------------------------------- paper trading end to end

def test_research_mode_blocks_and_approval_mode_waits(logged_in):
    aid = paper(logged_in)
    p = idea(logged_in, aid)
    assert p["status"] == "rejected" and "mode" in failed(p)
    set_mode(logged_in, "approval")
    p = idea(logged_in, aid)
    assert p["status"] == "awaiting_approval" and p["risk_amount"] == 25.0  # 0.25% of $10,000
    assert abs(p["quantity"] - 25.0 / 1000) < 1e-9 and p["reward_risk"] == 2.0


def test_bad_ideas_are_blocked_with_reasons(logged_in):
    set_mode(logged_in, "approval")
    aid = paper(logged_in)
    assert "stop_loss" in failed(idea(logged_in, aid, stop=61000))
    assert "reward_risk" in failed(idea(logged_in, aid, target=60500))
    assert "risk_pct" in failed(idea(logged_in, aid, risk=1.0))
    r = logged_in.post("/api/trading/proposals", json={"account_id": aid, "symbol": "ES", "side": "buy", "stop_loss": 1, "take_profit": 3})
    assert r.status_code == 400 and "No live price" in r.json()["detail"]


def test_market_rules_per_account():
    from app.risk import markets
    assert markets.allowed("BONK-USD", "binance", "live")[0] is False      # meme coins: research only
    assert markets.allowed("EURUSD", "binance", "live")[0] is False        # exchanges: crypto only
    assert markets.allowed("USDNGN", "mt5", "live")[0] is False            # exotic: demo only
    assert markets.allowed("USDNGN", "mt5", "demo")[0] is True
    assert markets.allowed("XAUUSD", "mt5", "live")[0] is True
    assert markets.exchange_symbol("SOL-USD", "okx") == "SOL-USDT-SWAP" and markets.exchange_symbol("SOL-USD", "bybit") == "SOLUSDT"


def test_paper_trade_open_close_and_journal(logged_in):
    set_mode(logged_in, "approval")
    aid = paper(logged_in)
    p = idea(logged_in, aid)
    r = logged_in.post(f"/api/trading/proposals/{p['id']}/approve").json()
    assert r["status"] == "filled"
    ov = logged_in.get("/api/trading/overview").json()
    pos = ov["open_positions"][0]
    assert pos["side"] == "buy" and pos["stop_verified"] and pos["entry_price"] > 60000  # paid half the spread + slippage
    PRICES["BTC-USD"] = 61000.0
    acct = logged_in.get("/api/portfolio").json()["accounts"][0]
    assert acct["summary"]["positions"] == 1
    r = logged_in.post(f"/api/trading/positions/{pos['id']}/close").json()
    assert r["status"] == "closed" and r["pnl"] > 0
    assert logged_in.post(f"/api/trading/proposals/{p['id']}/approve").status_code == 400  # can't approve twice
    kinds = [e["kind"] for e in logged_in.get("/api/journal").json()["entries"]]
    for k in ("idea", "risk_passed", "approved", "filled", "closed"):
        assert k in kinds
    eq = logged_in.get("/api/portfolio").json()["accounts"][0]["summary"]["equity"]
    assert eq == pytest.approx(10000 + r["pnl"], abs=0.01)


def test_journal_cannot_be_changed(logged_in):
    set_mode(logged_in, "approval")
    idea(logged_in, paper(logged_in))
    for sql in ("UPDATE journal_entries SET message='x'", "DELETE FROM journal_entries"):
        with pytest.raises(DBAPIError):
            with db_engine.begin() as c:
                c.execute(text(sql))


def test_paper_stop_hit_and_daily_loss_limit_stops_trading(logged_in):
    set_mode(logged_in, "approval")
    aid = paper(logged_in, balance=1000)
    with SessionLocal() as db:
        st = db.get(UserSettings, db.query(User).one().id)
        st.risk_per_trade_pct, st.daily_loss_limit_pct = 2.0, 1.0
        db.commit()
    # $20 at risk with a $3,000 stop distance: 0.0067 BTC ≈ $400, so no leverage is needed
    p = idea(logged_in, aid, risk=2.0, stop=57000, target=66000)
    assert logged_in.post(f"/api/trading/proposals/{p['id']}/approve").json()["status"] == "filled"
    PRICES["BTC-USD"] = 56900.0  # past the stop
    ov = logged_in.get("/api/trading/overview").json()
    closed = ov["closed_positions"][0]
    assert closed["close_reason"] == "stop-loss" and closed["pnl"] < -20
    assert ov["paused"] and "Daily loss limit" in ov["paused_reason"]
    PRICES["BTC-USD"] = 60000.0
    assert "emergency_stop" in failed(idea(logged_in, aid))
    assert any(n["kind"] == "emergency_stop" for n in logged_in.get("/api/notifications").json()["items"])


def test_approval_rechecks_price(logged_in):
    set_mode(logged_in, "approval")
    p = idea(logged_in, paper(logged_in))
    PRICES["BTC-USD"] = 61000.0  # moved >0.5% since the idea
    r = logged_in.post(f"/api/trading/proposals/{p['id']}/approve").json()
    assert r["status"] == "rejected" and "price_fresh" in failed(r)


def test_expired_ideas(logged_in):
    set_mode(logged_in, "approval")
    p = idea(logged_in, paper(logged_in))
    with db_engine.begin() as c:
        c.execute(text("UPDATE trade_proposals SET expires_at = now() - interval '1 minute'"))
    ov = logged_in.get("/api/trading/overview").json()
    assert ov["proposals"][0]["status"] == "expired"


def test_emergency_stop_cancels_and_resume(logged_in):
    set_mode(logged_in, "approval")
    aid = paper(logged_in)
    p = idea(logged_in, aid)
    r = logged_in.post("/api/trading/emergency-stop", json={"reason": "test", "close_all": True}).json()
    assert r["cancelled"] == 1
    ov = logged_in.get("/api/trading/overview").json()
    assert ov["paused"] and ov["proposals"][0]["status"] == "cancelled"
    logged_in.post("/api/trading/resume")
    assert logged_in.get("/api/trading/overview").json()["paused"] is False


def test_emergency_close_all_closes_paper_positions(logged_in):
    set_mode(logged_in, "approval")
    aid = paper(logged_in)
    logged_in.post(f"/api/trading/proposals/{idea(logged_in, aid)['id']}/approve")
    r = logged_in.post("/api/trading/emergency-stop", json={"close_all": True}).json()
    assert r["closing"] == ["BTC-USD"]
    assert logged_in.get("/api/trading/overview").json()["open_positions"] == []


def test_max_positions_and_duplicate(logged_in):
    set_mode(logged_in, "approval")
    aid = paper(logged_in)
    logged_in.post(f"/api/trading/proposals/{idea(logged_in, aid)['id']}/approve")
    assert "duplicate" in failed(idea(logged_in, aid))
    logged_in.post(f"/api/trading/proposals/{idea(logged_in, aid, symbol='ETH-USD', stop=2950, target=3100)['id']}/approve")
    assert "max_positions" in failed(idea(logged_in, aid, symbol="EURUSD", stop=1.09, target=1.12))


def test_forex_paper_size_converts_currency(logged_in):
    set_mode(logged_in, "approval")
    aid = paper(logged_in)
    p = idea(logged_in, aid, symbol="USDJPY", stop=149.0, target=152.0)
    # $25 risk, stop 1 yen away, 1 yen = 1/150 dollars → 3,750 units
    assert p["status"] == "awaiting_approval" and p["quantity"] == pytest.approx(3750, rel=1e-6)


# ---------------------------------------------------------------- autonomous mode

def _practice(n, user_email=None):
    with SessionLocal() as db:
        u = db.query(User).one() if not user_email else db.query(User).filter_by(email=user_email).one()
        a = db.query(ConnectedAccount).filter_by(user_id=u.id, provider="paper").first()
        for _ in range(n):
            db.add(TradePosition(user_id=u.id, account_id=a.id, symbol="BTC-USD", side="buy", quantity=0.001, entry_price=1, stop_loss=0.9,
                                 take_profit=1.2, status="closed", stop_verified=True, closed_at=datetime.now(timezone.utc) - timedelta(days=9),
                                 pnl=0.0, exit_price=1, close_reason="take-profit"))
        db.commit()


def test_autonomous_needs_practice_and_never_applies_to_ai_or_real_money(logged_in):
    aid = paper(logged_in)
    r = logged_in.patch("/api/settings", json={"operating_mode": "autonomous"})
    assert r.status_code == 403 and "5 finished" in r.json()["detail"]
    _practice(5)
    set_mode(logged_in, "autonomous")
    with SessionLocal() as db:
        u = db.query(User).one()
        s = T.propose(db, u, aid, "BTC-USD", "buy", 59000, 62000, None, "strategy", "signal", automatic=True)
        db.commit()
        assert s.status == "rejected" and "watchdog" in s.risk_check["failed"][0].lower() or any(
            c["key"] == "watchdog" and not c["passed"] for c in s.risk_check["checks"])  # automatic trading needs the PC watcher
    watchdog_now()
    with SessionLocal() as db:
        u = db.query(User).one()
        s = T.propose(db, u, aid, "BTC-USD", "buy", 59000, 62000, None, "strategy", "signal", automatic=True)
        db.commit()
        assert s.status == "filled" and s.decided_by == "autonomous"
        ai = run_tool(ToolContext(db=db, user=u), "propose_trade", {"account_id": aid, "symbol": "ETH-USD", "side": "buy",
                                                                    "stop_loss": 2950, "take_profit": 3100, "reason": "test", "confidence": 70})
        assert ai["created"] and ai["status"] == "awaiting_approval" and "cannot approve" in ai["note"]


# ---------------------------------------------------------------- exchange accounts (through the gateway)

def crypto_account(c, gw, env="live", trade=True) -> str:
    gw["read"] = read_data(trade=trade)
    aid = c.post("/api/connections", json={"provider": "binance", "environment": env, "label": "Binance"}).json()["account"]["id"]
    assert c.post(f"/api/connections/{aid}/keys", json={"api_key": "AKEY-1234-abcd", "api_secret": "S" * 20}).json()["ok"]
    return aid


def watchdog_now():
    with db_engine.begin() as c:
        c.execute(text("UPDATE user_settings SET watchdog_seen_at = now()"))


def test_demo_exchange_trade_with_verified_stop(logged_in, gw):
    set_mode(logged_in, "approval")
    aid = crypto_account(logged_in, gw, env="demo")
    assert "account" in failed(idea(logged_in, aid))  # read-only until switched on
    assert logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "demo_trading"}).json()["access_mode"] == "demo_trading"
    p = idea(logged_in, aid)
    r = logged_in.post(f"/api/trading/proposals/{p['id']}/approve").json()
    assert r["status"] == "filled", r
    prov, env, order = gw["orders"][0]
    assert (prov, env) == ("binance", "demo") and order["symbol"] == "BTCUSDT" and order["stop_loss"] == 59000
    assert order["quantity"] == pytest.approx(2.5 / 1000)  # 0.25% of $1,000 over a $1,000 stop distance
    pos = logged_in.get("/api/trading/overview").json()["open_positions"][0]
    assert pos["stop_verified"] and pos["broker_symbol"] == "BTCUSDT"


def test_unconfirmed_stop_means_no_position(logged_in, gw):
    set_mode(logged_in, "approval")
    aid = crypto_account(logged_in, gw, env="demo")
    logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "demo_trading"})
    gw["order_result"] = {"filled_qty": 0.0025, "fill_price": 60000, "stop_verified": False, "closed_for_safety": True}
    r = logged_in.post(f"/api/trading/proposals/{idea(logged_in, aid)['id']}/approve").json()
    assert r["status"] == "failed"
    assert logged_in.get("/api/trading/overview").json()["open_positions"] == []
    assert any(e["kind"] == "closed_for_safety" for e in logged_in.get("/api/journal").json()["entries"])


def test_unclear_answer_is_never_resent(logged_in, gw):
    set_mode(logged_in, "approval")
    aid = crypto_account(logged_in, gw, env="demo")
    logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "demo_trading"})
    gw["order_error"] = TimeoutError("slow")
    r = logged_in.post(f"/api/trading/proposals/{idea(logged_in, aid)['id']}/approve").json()
    assert r["status"] == "sent"
    ov = logged_in.get("/api/trading/overview").json()
    assert ov["orders"][0]["status"] == "unknown" and len(gw["orders"]) == 1
    assert "duplicate" in failed(idea(logged_in, aid))


def test_position_closed_at_exchange_is_reconciled(logged_in, gw):
    set_mode(logged_in, "approval")
    aid = crypto_account(logged_in, gw, env="demo")
    logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "demo_trading"})
    logged_in.post(f"/api/trading/proposals/{idea(logged_in, aid)['id']}/approve")
    with db_engine.begin() as c:
        c.execute(text("UPDATE trade_positions SET opened_at = now() - interval '1 hour'"))
        c.execute(text("UPDATE connected_accounts SET last_sync_at = now() - interval '5 minutes'"))
    gw["read"] = read_data()
    gw["read"]["trades"] = [{"id": "pnl-1", "symbol": "BTCUSDT", "side": "close", "quantity": 0, "price": 0, "fee": None, "fee_currency": None,
                             "realized_pl": -2.5, "pl_currency": "USDT", "executed_at": datetime.now(timezone.utc).isoformat(), "kind": "trade"}]
    logged_in.post(f"/api/connections/{aid}/sync")
    closed = logged_in.get("/api/trading/overview").json()["closed_positions"][0]
    assert closed["close_reason"] == "closed at the broker" and closed["pnl"] == -2.5


def test_real_money_unlock_checklist_caps_and_approval(logged_in, gw):
    aid = crypto_account(logged_in, gw, env="live")
    paper(logged_in)
    r = logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "live_trading", "password": "StrongPass123", "phrase": "I accept real-money risk"})
    assert r.status_code == 400 and "finished paper or demo trades" in r.json()["detail"]
    st = logged_in.get("/api/risk/status").json()
    chk = {i["key"]: i["passed"] for i in st["accounts"][0]["live_checklist"]["items"]}
    assert chk["self_test"] and chk["permissions"] and not chk["practice"] and not chk["watchdog"] and not chk["mode"]
    _practice(5)
    set_mode(logged_in, "approval")
    watchdog_now()
    assert logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "live_trading", "password": "wrong", "phrase": "I accept real-money risk"}).status_code == 403
    assert logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "live_trading", "password": "StrongPass123", "phrase": "yes"}).status_code == 400
    r = logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "live_trading", "password": "StrongPass123", "phrase": "I accept real-money risk"})
    assert r.json()["access_mode"] == "live_trading"
    # $1,000 × 0.25% = $2.50 > $2 real-money cap → blocked
    assert "live_risk_cap" in failed(idea(logged_in, aid))
    p = idea(logged_in, aid, risk=0.2)  # $2.00
    assert p["status"] == "awaiting_approval"
    with db_engine.begin() as c:
        c.execute(text("UPDATE user_settings SET watchdog_seen_at = now() - interval '10 minutes'"))
    r = logged_in.post(f"/api/trading/proposals/{p['id']}/approve").json()
    assert r["status"] == "rejected" and "watchdog" in failed(r)  # PC watcher offline → real money waits
    watchdog_now()
    p = idea(logged_in, aid, risk=0.2, symbol="ETH-USD", stop=2950, target=3100)
    assert logged_in.post(f"/api/trading/proposals/{p['id']}/approve").json()["status"] == "filled"
    assert gw["orders"][-1][1] == "live"
    assert logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "read_only"}).json()["access_mode"] == "read_only"


def test_withdraw_key_cannot_trade(logged_in, gw):
    gw["read"] = read_data()
    aid = crypto_account(logged_in, gw, env="demo")
    with db_engine.begin() as c:
        c.execute(text("UPDATE connected_accounts SET permissions = '{\"trade\": true, \"withdraw\": true}'"))
    assert logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "demo_trading"}).status_code == 400


def test_database_refuses_live_mode_on_demo_account(logged_in, gw):
    crypto_account(logged_in, gw, env="demo")
    with pytest.raises(DBAPIError):
        with db_engine.begin() as c:
            c.execute(text("UPDATE connected_accounts SET access_mode='live_trading'"))


# ---------------------------------------------------------------- MT5 via the PC connector

def mt5_push(raw, token, trading=True, positions=None, deals=None, sl=1.095):
    body = {"connector_version": "2.0", "trading_enabled": trading,
            "account": {"login": 7001, "server": "Demo", "company": "B", "currency": "USD", "balance": 1000, "equity": 1000, "margin": 0,
                        "margin_free": 1000, "profit": 0, "leverage": 100, "trade_mode": 0, "trade_allowed": True},
            "positions": positions if positions is not None else [], "orders": [], "deals": deals or []}
    return raw.post("/api/connector/mt5/push", json=body, headers={"authorization": f"Bearer {token}"})


def test_mt5_order_goes_through_the_pc(logged_in):
    set_mode(logged_in, "approval")
    created = logged_in.post("/api/connections", json={"provider": "mt5", "environment": "demo", "label": "MT5 demo"}).json()
    aid, token = created["account"]["id"], created["connector_token"]
    raw = TestClient(logged_in.app)
    assert mt5_push(raw, token).json()["work"]["trading_allowed"] is False  # read-only until switched on
    logged_in.post(f"/api/risk/accounts/{aid}/mode", json={"mode": "demo_trading"})
    p = idea(logged_in, aid, symbol="EURUSD", stop=1.095, target=1.11)
    assert p["status"] == "awaiting_approval" and p["quantity"] is None
    assert logged_in.post(f"/api/trading/proposals/{p['id']}/approve").json()["status"] == "sent"
    with db_engine.begin() as c:
        c.execute(text("UPDATE connected_accounts SET last_sync_at = now() - interval '1 minute'"))
    assert mt5_push(raw, token, trading=False).json()["work"]["orders"] == []  # connector switch off → nothing handed out
    with db_engine.begin() as c:
        c.execute(text("UPDATE connected_accounts SET last_sync_at = now() - interval '1 minute'"))
    work = mt5_push(raw, token).json()["work"]
    o = work["orders"][0]
    assert o["action"] == "open" and o["symbol"] == "EURUSD" and o["stop_loss"] == 1.095 and o["risk_amount"] == 2.5
    assert o["max_notional"] == 1000
    r = raw.post("/api/connector/mt5/result", json={"client_order_id": o["client_order_id"], "ok": True, "ticket": 555,
                                                    "broker_symbol": "EURUSD.m", "volume": 0.05, "units": 5000, "price": 1.1001,
                                                    "sl": 1.095, "sl_confirmed": True, "risk_money": 2.55},
                 headers={"authorization": f"Bearer {token}"})
    assert r.json()["ok"]
    pos = logged_in.get("/api/trading/overview").json()["open_positions"][0]
    assert pos["stop_verified"] and pos["broker_symbol"] == "EURUSD.m"
    # stop missing at the broker → PC is asked to put it back
    with db_engine.begin() as c:
        c.execute(text("UPDATE connected_accounts SET last_sync_at = now() - interval '1 minute'"))
        c.execute(text("UPDATE trade_positions SET opened_at = now() - interval '1 hour'"))
    nostop = [{"ticket": 555, "symbol": "EURUSD.m", "type": 0, "volume": 0.05, "price_open": 1.1001, "price_current": 1.1, "sl": 0, "tp": 0, "profit": -0.5}]
    acts = mt5_push(raw, token, positions=nostop).json()["work"]["actions"]
    assert acts == [{"type": "set_stop", "ticket": "555", "stop_loss": 1.095, "take_profit": 1.11}]
    # position gone at the broker → closed with the broker's result
    with db_engine.begin() as c:
        c.execute(text("UPDATE connected_accounts SET last_sync_at = now() - interval '1 minute'"))
    now = int(datetime.now(timezone.utc).timestamp())
    deals = [{"ticket": 900, "symbol": "EURUSD.m", "type": 1, "entry": 1, "volume": 0.05, "price": 1.095, "profit": -2.5,
              "commission": -0.1, "swap": 0, "time": now, "position_id": 555}]
    mt5_push(raw, token, positions=[], deals=deals)
    closed = logged_in.get("/api/trading/overview").json()["closed_positions"][0]
    assert closed["close_reason"] == "closed at the broker" and closed["pnl"] == -2.5


def test_mt5_watchdog_heartbeat(logged_in):
    token = logged_in.post("/api/connections", json={"provider": "mt5", "environment": "demo"}).json()["connector_token"]
    assert logged_in.get("/api/risk/status").json()["watchdog_ok"] is False
    mt5_push(TestClient(logged_in.app), token)
    assert logged_in.get("/api/risk/status").json()["watchdog_ok"] is True


# ---------------------------------------------------------------- isolation

def test_other_users_cannot_touch_my_trades(client):
    register(client, "a@example.com")
    set_mode(client, "approval")
    aid = paper(client)
    pid = idea(client, aid)["id"]
    client.post("/api/auth/logout")
    client.cookies.clear()
    register(client, "b@example.com")
    assert client.post(f"/api/trading/proposals/{pid}/approve").status_code == 404
    assert client.post("/api/trading/proposals", json={"account_id": aid, "symbol": "BTC-USD", "side": "buy", "stop_loss": 59000,
                                                       "take_profit": 62000}).status_code == 404
    assert client.get("/api/journal").json()["entries"] == []


# ---------------------------------------------------------------- strategy signals

def test_latest_signal_matches_test_engine_rules():
    from app.strategy import rules as R
    EMA = {"direction": "both",
           "entry_long": {"all": [{"left": {"ind": "ema", "period": 3}, "op": "crosses_above", "right": {"ind": "ema", "period": 6}}]},
           "entry_short": {"all": [{"left": {"ind": "ema", "period": 3}, "op": "crosses_below", "right": {"ind": "ema", "period": 6}}]},
           "stop": {"type": "percent", "value": 1}, "target": {"type": "r_multiple", "value": 2}}
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    closes = [100 - i * 0.5 for i in range(30)] + [95]  # falling, then one sharp rise on the last candle
    candles = [{"time": (t0 + timedelta(days=i)).isoformat(), "open": c, "high": c + 0.5, "low": c - 0.5, "close": c} for i, c in enumerate(closes)]
    EMA = R.validate(EMA)
    sig = SE.latest_signal(indicators.Book(candles), EMA, 0.01)
    assert sig and sig["side"] == "buy" and sig["stop"] == pytest.approx(95 * 0.99) and sig["target"] == pytest.approx(95 + 2 * 0.95)
    assert SE.latest_signal(indicators.Book(candles[:-1]), EMA, 0.01) is None


def _spec_with_run(verdict="passed", summary=None):
    with SessionLocal() as db:
        u = db.query(User).one()
        src = AcademySource(user_id=u.id, kind="note", title="n", status="ready", progress=100, meta={}, text="x")
        db.add(src)
        db.flush()
        sp = StrategySpec(user_id=u.id, source_id=src.id, name="Cross", fields={}, completeness_pct=90)
        db.add(sp)
        db.flush()
        rl = StrategyRules(user_id=u.id, spec_id=sp.id, version=1, rules={"stop": {"type": "percent", "value": 1}}, made_by="you",
                           spec_updated_at=sp.updated_at, confirmed_at=datetime.now(timezone.utc))
        db.add(rl)
        db.flush()
        db.add(BacktestRun(user_id=u.id, spec_id=sp.id, rules_id=rl.id, strategy_name="Cross", symbol="BTC-USD", data_symbol="BTC-USD",
                           timeframe="1day", settings={}, status="done", verdict=verdict, gates={},
                           results={"summary": summary or {"trades": 60, "win_rate_pct": 50, "expectancy_r": 0.4, "max_drawdown_pct": 8}},
                           finished_at=datetime.now(timezone.utc) + timedelta(seconds=5), created_at=datetime.now(timezone.utc) + timedelta(seconds=5)))
        db.commit()
        return str(sp.id)


def test_strategy_activation_rules(logged_in, gw):
    aid = paper(logged_in)
    failed_spec = _spec_with_run("failed")
    r = logged_in.post("/api/trading/strategies", json={"spec_id": failed_spec, "account_id": aid})
    assert r.status_code == 400 and "Passed" in r.json()["detail"]
    sid = _spec_with_run("passed")
    assert logged_in.post("/api/trading/strategies", json={"spec_id": sid, "account_id": aid, "risk_pct": 3}).status_code == 200
    act = logged_in.get("/api/trading/strategies").json()["active"][0]
    assert act["symbol"] == "BTC-USD" and act["risk_pct"] == 0.25  # never above the user's own limit
    demo = crypto_account(logged_in, gw, env="demo")
    mixed = _spec_with_run("mixed")
    assert logged_in.post("/api/trading/strategies", json={"spec_id": mixed, "account_id": demo}).status_code == 400


# ---------------------------------------------------------------- Phase 8

def test_predictions_resolve_and_calibrate(logged_in):
    set_mode(logged_in, "approval")
    aid = paper(logged_in)
    with SessionLocal() as db:
        u = db.query(User).one()
        for i in range(10):
            run_tool(ToolContext(db=db, user=u), "propose_trade", {"account_id": aid, "symbol": "BTC-USD", "side": "buy", "stop_loss": 59000,
                                                                   "take_profit": 62000, "reason": f"idea {i}", "confidence": 80})
        assert db.query(PredictionRecord).count() == 10
        db.execute(text("UPDATE prediction_records SET due_at = now() - interval '1 minute'"))
        db.commit()
    PRICES["BTC-USD"] = 59000.0  # every 'buy' call was wrong
    perf = logged_in.get("/api/performance").json()["accuracy"]
    ai = perf["by_source"]["ai_idea"]
    assert ai["count"] == 10 and ai["hit_rate_pct"] == 0
    assert perf["calibration"][0]["verdict"] == "over-confident" and perf["calibration"][0]["stated_pct"] == 80


def test_weak_strategy_is_switched_off(logged_in):
    aid = paper(logged_in)
    sid = _spec_with_run("passed")
    logged_in.post("/api/trading/strategies", json={"spec_id": sid, "account_id": aid})
    with SessionLocal() as db:
        u = db.query(User).one()
        for i in range(10):
            db.add(TradePosition(user_id=u.id, account_id=aid, strategy_spec_id=sid, symbol="BTC-USD", side="buy", quantity=0.001,
                                 entry_price=100, stop_loss=99, take_profit=102, risk_amount=10, status="closed", stop_verified=True,
                                 closed_at=datetime.now(timezone.utc), pnl=-10 if i < 7 else 20, exit_price=99, close_reason="stop-loss"))
        db.commit()
    s = logged_in.get("/api/performance").json()["strategies"][0]
    assert s["status"] == "weakening" and s["switched_off_now"] and s["real"]["expectancy_r"] == -0.1
    assert logged_in.get("/api/trading/strategies").json()["active"][0]["enabled"] is False


def test_ai_tools_risk_journal_performance(logged_in):
    set_mode(logged_in, "approval")
    idea(logged_in, paper(logged_in))
    with SessionLocal() as db:
        ctx = ToolContext(db=db, user=db.query(User).one())
        r = run_tool(ctx, "get_risk_status", {})
        assert r["mode"] == "approval" and r["risk_engine_self_test_ok"] and r["accounts"][0]["trading"] == "paper"
        assert run_tool(ctx, "get_journal", {})["entries"][0]["kind"] in ("risk_passed", "idea")
        assert "accuracy" in run_tool(ctx, "get_performance", {})
        bad = run_tool(ctx, "propose_trade", {"account_id": "nope", "symbol": "BTC-USD"})
        assert bad["created"] is False
        st = run_tool(ctx, "get_platform_status", {})
        assert st["current_phase"] == 8 and st["live_trading_enabled"] is False


def test_risk_limits_editable_within_safe_bounds(logged_in):
    r = logged_in.patch("/api/settings", json={"risk_per_trade_pct": 0.5, "max_positions": 3, "leverage_enabled": True})
    assert r.status_code == 200 and r.json()["risk_per_trade_pct"] == 0.5 and r.json()["leverage_enabled"] is True
    assert logged_in.patch("/api/settings", json={"risk_per_trade_pct": 3}).status_code == 422
    assert logged_in.patch("/api/settings", json={"daily_loss_limit_pct": 5}).status_code == 422  # bigger than weekly 2%
    assert any(e["kind"] == "settings" for e in logged_in.get("/api/journal").json()["entries"])
    r = logged_in.patch("/api/settings", json={"leverage_enabled": False})
    assert r.json()["leverage_enabled"] is False
