"""Phase 7: trading end to end — paper trades, the trade checker, approvals, the AI's idea tool, emergency stop,
the journal, crypto orders through the gateway (faked), the MT5 connector queue, the safety watcher,
the real-money unlock and strategy ideas. No real market data, exchange or broker is used."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.ai.tools import TOOLS_BY_NAME, ToolContext, run_tool
from app.core.db import SessionLocal, engine as db_engine
from app.models import (BacktestRun, ConnectedAccount, EncryptedCredential, PortfolioSnapshot, TradeJournal, TradeOrder, TradePosition,
                        TradeProposal, User)
from app.strategy import rules as R
from app.trading import prices, service as T, signals, tick
from tests.conftest import register

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # a Monday, markets open


@pytest.fixture(autouse=True)
def clean():
    yield
    with db_engine.begin() as c:
        c.execute(text("TRUNCATE connected_accounts, market_cache, backtest_runs CASCADE"))


@pytest.fixture
def market(monkeypatch):
    """Fake live prices and candles. Tests change m['prices'] and m['candles']."""
    m = {"prices": {"EURUSD": 1.1000, "BTC-USD": 50_000.0, "AAPL": 200.0, "XAUUSD": 2000.0, "GBPUSD": 1.27, "USDJPY": 150.0},
         "candles": [], "events": [], "open": True}

    def fq(db, symbol, now=None):
        p = m["prices"].get(symbol)
        return {"price": p, "bid": None, "ask": None, "age_minutes": 0.5, "market_open": m["open"], "source": "fake",
                "problem": None if p else "No price."}
    monkeypatch.setattr(prices, "fresh_quote", fq)
    monkeypatch.setattr(prices, "candles_since", lambda db, symbol, since: [c for c in m["candles"] if c["t"] + timedelta(minutes=5) > since])
    monkeypatch.setattr(T, "events_soon", lambda db, mk, now: (list(m["events"]), None))
    monkeypatch.setattr(T, "utcnow", lambda: NOW)
    return m


def me(db) -> User:
    return db.scalar(select(User).where(User.email == "ilias@example.com"))


def paper(c) -> str:
    r = c.post("/api/connections", json={"provider": "paper", "label": "Practice"})
    assert r.status_code == 200, r.text
    return r.json()["account"]["id"]


def mode(c, m):
    assert c.patch("/api/settings", json={"operating_mode": m}).status_code == 200


def idea(c, acct, **kw):
    body = {"account_id": acct, "symbol": "EURUSD", "side": "buy", "stop_loss": 1.0950, "take_profit": 1.1100, **kw}
    return c.post("/api/trading/proposals", json=body)


def candle(t, o, h, lo, cl):
    return {"t": t, "open": o, "high": h, "low": lo, "close": cl}


# ------------------------------------------------------------------ paper trading

def test_research_mode_blocks_and_the_reason_is_saved(logged_in, market):
    acct = paper(logged_in)
    r = idea(logged_in, acct, place=True).json()
    assert r["proposal"]["status"] == "blocked" and r["position"] is None
    assert any(c["key"] == "mode" and not c["ok"] for c in r["proposal"]["checks"])
    kinds = [e["kind"] for e in logged_in.get("/api/trading/journal").json()["entries"]]
    assert "idea" in kinds and "blocked" in kinds


def test_paper_trade_end_to_end(logged_in, market):
    acct = paper(logged_in)
    mode(logged_in, "paper")
    check = logged_in.post("/api/trading/check", json={"account_id": acct, "symbol": "EURUSD", "side": "buy",
                                                         "stop_loss": 1.0950, "take_profit": 1.1100}).json()
    assert check["passed"], check["failed"]
    assert check["size"]["risk_amount"] == 25.0  # 0.25% of $10,000
    assert logged_in.get("/api/trading/overview").json()["waiting"] == []  # the check saved nothing

    r = idea(logged_in, acct, place=True).json()
    assert r["proposal"]["status"] == "placed" and r["position"]["status"] == "open"
    pos = r["position"]
    assert pos["entry_price"] > 1.1000  # bought a bit above the middle price (spread + slippage)
    assert pos["stop_confirmed"] and pos["money"] == "paper"

    ov = logged_in.get("/api/trading/overview").json()
    assert len(ov["open"]) == 1 and ov["accounts"][0]["open_trades"] == 1
    port = logged_in.get("/api/portfolio").json()
    assert any(p["symbol"] == "EURUSD" for p in port["positions"])

    # the checker: a later candle reaches the target
    market["candles"] = [candle(NOW + timedelta(minutes=5), 1.1001, 1.1050, 1.0990, 1.1040),
                         candle(NOW + timedelta(minutes=10), 1.1040, 1.1105, 1.1030, 1.1100)]
    with SessionLocal() as db:
        p = db.get(TradePosition, uuid.UUID(pos["id"]))
        assert T.check_paper_position(db, p, NOW + timedelta(minutes=20)) == "closed"
        db.commit()
        assert p.close_reason == "take_profit" and p.pnl > 0
        a = db.get(ConnectedAccount, uuid.UUID(acct))
        assert T.account_state(db, a)["balance"] == pytest.approx(10_000 + p.pnl, abs=0.02)
    kinds = [e["kind"] for e in logged_in.get("/api/trading/journal").json()["entries"]]
    for k in ("idea", "waiting", "approved", "opened", "closed"):
        assert k in kinds


def test_stop_counts_first_when_both_touched_and_gaps_fill_at_open(logged_in, market):
    acct = paper(logged_in)
    mode(logged_in, "paper")
    pos = idea(logged_in, acct, place=True).json()["position"]
    market["candles"] = [candle(NOW - timedelta(minutes=5), 1.09, 1.20, 1.00, 1.1),  # before the trade: ignored
                         candle(NOW + timedelta(minutes=5), 1.1000, 1.1150, 1.0900, 1.1)]  # both touched → stop
    with SessionLocal() as db:
        p = db.get(TradePosition, uuid.UUID(pos["id"]))
        T.check_paper_position(db, p, NOW + timedelta(minutes=10))
        db.commit()
        assert p.close_reason == "stop_loss" and p.exit_price < 1.0950 + 1e-9 and p.pnl < 0
        assert p.pnl == pytest.approx(-25, abs=2)  # about the planned risk

    pos2 = idea(logged_in, acct, place=True, stop_loss=1.0900, take_profit=1.1200).json()["position"]
    market["candles"] = [candle(NOW + timedelta(minutes=5), 1.0800, 1.0850, 1.0790, 1.0800)]  # gap below the stop
    with SessionLocal() as db:
        p = db.get(TradePosition, uuid.UUID(pos2["id"]))
        T.check_paper_position(db, p, NOW + timedelta(minutes=10))
        db.commit()
        assert p.close_reason == "stop_loss" and p.exit_price < 1.0801


def test_close_by_hand_and_limits(logged_in, market):
    acct = paper(logged_in)
    mode(logged_in, "paper")
    pos = idea(logged_in, acct, place=True).json()["position"]
    # pressing twice gives the same idea back (no double trade)
    assert idea(logged_in, acct, place=True).json()["proposal"]["id"] == pos["proposal_id"]
    # one trade per market: a second, different idea is blocked
    r = idea(logged_in, acct, place=True, take_profit=1.1101).json()
    assert r["proposal"]["status"] == "blocked" and "No other open trade on this market" in r["proposal"]["failed"]
    market["prices"]["EURUSD"] = 1.1030
    c = logged_in.post(f"/api/trading/positions/{pos['id']}/close").json()["position"]
    assert c["status"] == "closed" and c["close_reason"] == "you" and c["pnl"] > 0
    assert logged_in.post(f"/api/trading/positions/{pos['id']}/close").status_code == 409


def test_news_and_closed_market_block(logged_in, market):
    acct = paper(logged_in)
    mode(logged_in, "paper")
    market["events"] = ["USD inflation at 13:30 UTC"]
    assert "No big news in the next hour" in idea(logged_in, acct, place=True).json()["proposal"]["failed"]
    market["events"], market["open"] = [], False
    assert "Market is open" in idea(logged_in, acct, place=True, take_profit=1.111).json()["proposal"]["failed"]


def test_paper_mode_refuses_other_accounts(logged_in, market):
    paper(logged_in)
    mode(logged_in, "paper")
    with SessionLocal() as db:
        u = me(db)
        a = ConnectedAccount(user_id=u.id, provider="binance", label="Bin demo", environment="demo", access_mode="demo_trading",
                             status="connected", permissions={"trade": True}, last_sync_at=NOW)
        db.add(a)
        db.commit()
        aid = str(a.id)
    r = logged_in.post("/api/trading/check", json={"account_id": aid, "symbol": "BTC-USD", "side": "buy", "stop_loss": 49000,
                                                     "take_profit": 53000}).json()
    assert "Your mode allows this account" in r["failed"]


# ------------------------------------------------------------------ ideas from the AI, approvals, expiry

def test_ai_can_only_create_ideas(logged_in, market):
    acct = paper(logged_in)
    mode(logged_in, "approval")
    with SessionLocal() as db:
        u = me(db)
        ctx = ToolContext(db=db, user=u)
        r = run_tool(ctx, "propose_trade", {"market": "EUR/USD", "side": "buy", "stop_loss": 1.095, "take_profit": 1.11,
                                            "reason": "Test idea"})
        assert r["idea_status"] == "waiting_for_user_approval" and r["account"] == "Practice"
        # no tool can approve: the only trading tools make ideas (find_trade_now uses a proven signal's own levels)
        assert [t.name for t in TOOLS_BY_NAME.values() if t.permission == "trading"] == ["propose_trade", "find_trade_now"]
        st = run_tool(ctx, "get_trading_status", {})
        assert len(st["ideas_waiting_for_approval"]) == 1 and st["ideas_waiting_for_approval"][0]["source"] == "ai"
        assert run_tool(ctx, "get_trade_journal", {})["data_available"]
    ov = logged_in.get("/api/trading/overview").json()
    pid = ov["waiting"][0]["id"]
    # the user's tap approves (checked again with a fresh price)
    r = logged_in.post(f"/api/trading/proposals/{pid}/approve").json()
    assert r["position"]["status"] == "open" and r["proposal"]["decided_by"] == "you"
    assert logged_in.post(f"/api/trading/proposals/{pid}/approve").status_code == 409


def test_another_user_cannot_touch_my_ideas(logged_in, market, client):
    acct = paper(logged_in)
    mode(logged_in, "approval")
    pid = idea(logged_in, acct).json()["proposal"]["id"]
    logged_in.post("/api/auth/logout")
    register(client, email="other@example.com")
    assert client.post(f"/api/trading/proposals/{pid}/approve").status_code == 404
    assert client.post("/api/trading/check", json={"account_id": acct, "symbol": "EURUSD", "side": "buy",
                                                     "stop_loss": 1.09, "take_profit": 1.12}).status_code == 404


def test_reject_and_expiry(logged_in, market, monkeypatch):
    acct = paper(logged_in)
    mode(logged_in, "approval")
    p1 = idea(logged_in, acct).json()["proposal"]
    assert p1["status"] == "waiting"
    assert logged_in.post(f"/api/trading/proposals/{p1['id']}/reject").json()["proposal"]["status"] == "rejected"
    p2 = idea(logged_in, acct, take_profit=1.112).json()["proposal"]
    with SessionLocal() as db:
        out = tick.run(db, None, now=NOW + timedelta(minutes=11))
        assert out["expired"] == 1
        assert db.get(TradeProposal, uuid.UUID(p2["id"])).status == "expired"


def test_approval_rechecks_with_a_fresh_price(logged_in, market):
    acct = paper(logged_in)
    mode(logged_in, "approval")
    pid = idea(logged_in, acct).json()["proposal"]["id"]
    market["prices"]["EURUSD"] = 1.0940  # price fell through the stop before approval
    r = logged_in.post(f"/api/trading/proposals/{pid}/approve")
    assert r.status_code == 409 and "checked again" in r.json()["detail"]
    with SessionLocal() as db:
        assert db.get(TradeProposal, uuid.UUID(pid)).status == "blocked"


# ------------------------------------------------------------------ emergency stop and the journal

def test_emergency_stop_blocks_and_closes(logged_in, market):
    acct = paper(logged_in)
    mode(logged_in, "approval")
    pos = idea(logged_in, acct, place=True).json()["position"]
    waiting = idea(logged_in, acct, symbol="GBPUSD", stop_loss=1.26, take_profit=1.29).json()["proposal"]
    assert waiting["status"] == "waiting"
    r = logged_in.post("/api/trading/emergency", json={"on": True, "close_all": True}).json()
    assert r["emergency_stop"] and r["closing"] == 1
    ov = logged_in.get("/api/trading/overview").json()
    assert ov["emergency_stop"] and ov["open"] == [] and ov["waiting"] == []
    assert ov["closed"][0]["close_reason"] == "emergency_stop"
    assert "Emergency stop is off" in idea(logged_in, acct, symbol="AAPL", stop_loss=195, take_profit=215).json()["proposal"]["failed"]
    logged_in.post("/api/trading/emergency", json={"on": False})
    assert logged_in.get("/api/trading/overview").json()["emergency_stop"] is False


def test_journal_cannot_be_changed(logged_in, market):
    acct = paper(logged_in)
    idea(logged_in, acct)
    with SessionLocal() as db:
        row = db.scalar(select(TradeJournal).limit(1))
        with pytest.raises(DBAPIError):
            db.execute(text("UPDATE trade_journal SET summary = 'x' WHERE id = :i"), {"i": row.id})
            db.commit()
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM trade_journal WHERE id = :i"), {"i": row.id})
            db.commit()


def test_paper_reset_and_remove_refused_with_open_trades(logged_in, market):
    acct = paper(logged_in)
    mode(logged_in, "paper")
    idea(logged_in, acct, place=True)
    assert logged_in.post(f"/api/connections/{acct}/paper-reset", json={"balance": 5000}).status_code == 409
    assert logged_in.delete(f"/api/connections/{acct}").status_code == 409


# ------------------------------------------------------------------ crypto exchanges (gateway faked)

@pytest.fixture
def crypto_acct(logged_in, market, monkeypatch):
    with SessionLocal() as db:
        u = me(db)
        a = ConnectedAccount(user_id=u.id, provider="binance", label="Binance demo", environment="demo", access_mode="read_only",
                             status="connected", permissions={"read": True, "trade": True, "withdraw": False}, last_sync_at=NOW,
                             base_currency="USDT")
        db.add(a)
        db.flush()
        db.add(EncryptedCredential(account_id=a.id, sealed="SEALED", key_id="k", api_key_hint="…abcd"))
        db.add(PortfolioSnapshot(account_id=a.id, taken_at=NOW, currency="USDT", equity=1000.0, available=1000.0, balances=[
            {"asset": "USDT", "free": 1000.0, "locked": 0, "value": 1000.0, "wallet": "spot"}], positions=[], open_orders=[], checks={},
            source="gateway"))
        db.commit()
        aid = str(a.id)
    calls = []
    answers = {"open_protected": {"ok": True, "order_id": "1", "filled_qty": 0.0005, "net_qty": 0.0005, "avg_price": 50_010.0,
                                  "fee_quote": 0.03, "stop_order_id": "S1", "stop_confirmed": True, "closed_again": False},
               "close": {"ok": True, "sold_qty": 0.0005, "avg_price": 51_000.0, "fee_quote": 0.03},
               "status": {"ok": True, "stop_status": "open", "price": 50_500.0, "free_base": 0.0005}}

    def fake_trade(provider, environment, sealed, req):
        calls.append(req)
        a = answers[req["action"]]
        if isinstance(a, Exception):
            raise a
        return dict(a)
    from app.brokers import gateway
    monkeypatch.setattr(gateway, "trade", fake_trade)
    return {"id": aid, "calls": calls, "answers": answers}


def test_demo_crypto_needs_trading_switched_on_and_is_buy_only(logged_in, crypto_acct):
    mode(logged_in, "approval")
    aid = crypto_acct["id"]
    body = {"account_id": aid, "symbol": "BTC-USD", "side": "buy", "stop_loss": 49_000, "take_profit": 53_000}
    assert "Account can trade" in logged_in.post("/api/trading/check", json=body).json()["failed"]
    assert logged_in.post(f"/api/trading/accounts/{aid}/trading", json={"on": True}).json()["access_mode"] == "demo_trading"
    assert logged_in.post("/api/trading/check", json=body).json()["passed"]
    sell = logged_in.post("/api/trading/check", json={**body, "side": "sell", "stop_loss": 51_000, "take_profit": 47_000}).json()
    assert "This account can trade this market" in sell["failed"]
    eur = logged_in.post("/api/trading/check", json={**body, "symbol": "EURUSD", "stop_loss": 1.09, "take_profit": 1.12}).json()
    assert "This account can trade this market" in eur["failed"]


def test_crypto_buy_with_confirmed_stop_then_close(logged_in, crypto_acct):
    mode(logged_in, "approval")
    aid = crypto_acct["id"]
    logged_in.post(f"/api/trading/accounts/{aid}/trading", json={"on": True})
    r = logged_in.post("/api/trading/proposals", json={"account_id": aid, "symbol": "BTC-USD", "side": "buy", "stop_loss": 49_000,
                                                        "take_profit": 53_000, "place": True}).json()
    pos = r["position"]
    assert pos["status"] == "open" and pos["stop_confirmed"] and pos["broker_symbol"] == "BTCUSDT" and pos["money"] == "demo"
    sent = crypto_acct["calls"][0]
    assert sent["action"] == "open_protected" and sent["stop_price"] == 49_000 and 0 < sent["quote_amount"] <= 1000
    c = logged_in.post(f"/api/trading/positions/{pos['id']}/close").json()["position"]
    assert c["status"] == "closed" and c["exit_price"] == 51_000 and c["pnl"] > 0
    assert crypto_acct["calls"][-1]["action"] == "close" and crypto_acct["calls"][-1]["stop_order_id"] == "S1"


def test_crypto_without_stop_is_sold_again_and_unknown_results_alert(logged_in, crypto_acct):
    mode(logged_in, "approval")
    aid = crypto_acct["id"]
    logged_in.post(f"/api/trading/accounts/{aid}/trading", json={"on": True})
    crypto_acct["answers"]["open_protected"] = {"ok": True, "order_id": "1", "filled_qty": 0.0005, "net_qty": 0.0005, "avg_price": 50_000,
                                                "fee_quote": 0.03, "stop_confirmed": False, "closed_again": True, "close_avg_price": 49_990,
                                                "message": "Stop price would trigger immediately."}
    pos = logged_in.post("/api/trading/proposals", json={"account_id": aid, "symbol": "BTC-USD", "side": "buy", "stop_loss": 49_000,
                                                          "take_profit": 53_000, "place": True}).json()["position"]
    assert pos["status"] == "closed" and pos["close_reason"] == "no_stop"
    from app.brokers import gateway
    crypto_acct["answers"]["open_protected"] = gateway.GatewayUnavailable("timeout")
    pos = logged_in.post("/api/trading/proposals", json={"account_id": aid, "symbol": "ETH-USD", "side": "buy", "stop_loss": 1,
                                                          "take_profit": 10, "place": True}).json()
    # ETH has no fake price → blocked before anything is sent
    assert pos["proposal"]["status"] == "blocked"
    with SessionLocal() as db:
        u = me(db)
        p = T.create_proposal(db, u, account_id=aid, symbol="BTC-USD", side="buy", stop_loss=49_500, take_profit=52_000, source="you")
        db.commit()
        position = T.approve(db, u, p)
        db.commit()
        assert position.status == "failed" and position.broker_refs.get("unknown_result")
        notes = db.execute(text("SELECT title FROM notifications WHERE kind = 'trading_alert'")).scalars().all()
        assert "Check your exchange account" in notes


def test_crypto_checker_sees_stop_fill_and_target(logged_in, crypto_acct):
    mode(logged_in, "approval")
    aid = crypto_acct["id"]
    logged_in.post(f"/api/trading/accounts/{aid}/trading", json={"on": True})
    pos = logged_in.post("/api/trading/proposals", json={"account_id": aid, "symbol": "BTC-USD", "side": "buy", "stop_loss": 49_000,
                                                          "take_profit": 53_000, "place": True}).json()["position"]
    crypto_acct["answers"]["status"] = {"ok": True, "stop_status": "filled", "fill_price": 48_990, "price": 48_900, "free_base": 0}
    with SessionLocal() as db:
        p = db.get(TradePosition, uuid.UUID(pos["id"]))
        assert T.check_crypto_position(db, p) == "closed"
        db.commit()
        assert p.close_reason == "stopped_at_broker" and p.pnl < 0


# ------------------------------------------------------------------ MT5 connector and the safety watcher

def mt5_push(client, token, positions=(), deals=(), trade_allowed=True, allowed_in_connector=True):
    return client.post("/api/connector/mt5/push", headers={"authorization": f"Bearer {token}"}, json={
        "connector_version": "2.0", "trading_allowed_in_connector": allowed_in_connector,
        "account": {"login": 51234567, "currency": "USD", "balance": 50_000, "equity": 50_000, "margin": 0, "margin_free": 50_000,
                    "trade_mode": 0, "trade_allowed": trade_allowed, "server": "Demo", "company": "Broker"},
        "positions": list(positions), "orders": [], "deals": list(deals)})


def test_mt5_order_queue_end_to_end(logged_in, market, monkeypatch):
    mode(logged_in, "approval")
    r = logged_in.post("/api/connections", json={"provider": "mt5", "environment": "demo", "label": "MT5 demo"}).json()
    aid, token = r["account"]["id"], r["connector_token"]
    monkeypatch.setattr("app.brokers.service.utcnow", lambda: NOW)
    assert mt5_push(logged_in, token).status_code == 200
    assert logged_in.post(f"/api/trading/accounts/{aid}/trading", json={"on": True}).json()["access_mode"] == "demo_trading"
    pos = logged_in.post("/api/trading/proposals", json={"account_id": aid, "symbol": "EURUSD", "side": "buy", "stop_loss": 1.0950,
                                                          "take_profit": 1.1100, "place": True}).json()["position"]
    assert pos["status"] == "opening" and pos["broker_symbol"] == "EURUSD"
    # the connector asks for work (no cookie, no CSRF header: it uses its own code)
    orders = logged_in.get("/api/connector/mt5/orders", headers={"authorization": f"Bearer {token}"}).json()
    assert orders["trading_on"] and len(orders["orders"]) == 1
    o = orders["orders"][0]
    assert o["action"] == "open" and o["stop_loss"] == 1.0950 and o["risk_amount"] == 125.0
    assert logged_in.get("/api/connector/mt5/orders", headers={"authorization": f"Bearer {token}"}).json()["orders"] == []  # handed out once
    res = logged_in.post(f"/api/connector/mt5/orders/{o['id']}/result", headers={"authorization": f"Bearer {token}"},
                         json={"ok": True, "ticket": 777, "symbol": "EURUSDm", "volume": 0.25, "price": 1.10005,
                               "stop_loss": 1.095, "stop_confirmed": True})
    assert res.json()["ok"]
    ov = logged_in.get("/api/trading/overview").json()
    assert ov["open"][0]["status"] == "open" and ov["open"][0]["stop_confirmed"] and ov["open"][0]["broker_symbol"] == "EURUSDm"
    # the position disappears from MT5 with a closing deal at the target → closed by the broker
    monkeypatch.setattr("app.brokers.service.utcnow", lambda: NOW + timedelta(minutes=2))
    mt5_push(logged_in, token, deals=[{"ticket": 9, "position_id": 777, "symbol": "EURUSDm", "type": 1, "entry": 1, "volume": 0.25,
                                       "price": 1.1100, "profit": 248.75, "time": int(NOW.timestamp())}])
    ov = logged_in.get("/api/trading/overview").json()
    assert ov["open"] == [] and ov["closed"][0]["close_reason"] == "take_profit" and ov["closed"][0]["pnl"] == 248.75


def test_mt5_needs_trading_allowed_on_the_pc(logged_in, market, monkeypatch):
    r = logged_in.post("/api/connections", json={"provider": "mt5", "environment": "demo", "label": "MT5"}).json()
    monkeypatch.setattr("app.brokers.service.utcnow", lambda: NOW)
    mt5_push(logged_in, r["connector_token"], allowed_in_connector=False)
    resp = logged_in.post(f"/api/trading/accounts/{r['account']['id']}/trading", json={"on": True})
    assert resp.status_code == 400 and "Algo Trading" in resp.json()["detail"]


def test_real_money_unlock_checklist(logged_in, market, crypto_acct, monkeypatch):
    with SessionLocal() as db:
        u = me(db)
        live = ConnectedAccount(user_id=u.id, provider="binance", label="Binance real", environment="live", access_mode="read_only",
                                status="connected", permissions={"read": True, "trade": True, "withdraw": False}, last_sync_at=NOW,
                                base_currency="USDT")
        db.add(live)
        db.flush()
        db.add(PortfolioSnapshot(account_id=live.id, taken_at=NOW, currency="USDT", equity=300.0, available=300.0, balances=[
            {"asset": "USDT", "free": 300.0, "locked": 0, "value": 300.0, "wallet": "spot"}], positions=[], open_orders=[], checks={},
            source="gateway"))
        db.add(EncryptedCredential(account_id=live.id, sealed="SEALED", key_id="k", api_key_hint="…wxyz"))
        db.commit()
        lid = str(live.id)
    items = logged_in.get(f"/api/trading/accounts/{lid}/live-checklist").json()
    assert not items["ready"]
    bad = {i["key"] for i in items["items"] if not i["ok"]}
    assert {"practice", "demo_same_broker", "watcher"} <= bad
    # Demo trading can't be switched on for a real account; real money needs the checklist
    assert logged_in.post(f"/api/trading/accounts/{lid}/trading", json={"on": True}).status_code == 400
    r = logged_in.post(f"/api/trading/accounts/{lid}/unlock", json={"password": "StrongPass123", "confirm_text": T.LIVE_CONFIRM_TEXT})
    assert r.status_code == 409 and "Not yet" in r.json()["detail"]
    # meet the checklist: 5 finished practice trades incl. 1 Binance demo trade with a confirmed stop, and the watcher online
    with SessionLocal() as db:
        u = me(db)
        demo = db.get(ConnectedAccount, uuid.UUID(crypto_acct["id"]))
        for i in range(5):
            pr = TradeProposal(user_id=u.id, account_id=demo.id, symbol="BTC-USD", side="buy", entry_price=100, stop_loss=90,
                               take_profit=120, risk_pct=0.25, source="you", status="placed", risk_check={},
                               idempotency_key=f"seed{i}", expires_at=NOW)
            db.add(pr)
            db.flush()
            db.add(TradePosition(user_id=u.id, account_id=demo.id, proposal_id=pr.id, money="demo", provider="binance", symbol="BTC-USD",
                                 side="buy", stop_loss=90, take_profit=120, status="closed", stop_confirmed=True, pnl=1.0,
                                 closed_at=NOW - timedelta(days=2)))
        db.add(ConnectedAccount(user_id=u.id, provider="mt5", label="PC watcher", environment="demo", status="connected",
                                last_sync_at=NOW - timedelta(minutes=1)))
        db.commit()
    monkeypatch.setattr("app.trading.service.utcnow", lambda: NOW)
    assert logged_in.get(f"/api/trading/accounts/{lid}/live-checklist").json()["ready"]
    assert logged_in.post(f"/api/trading/accounts/{lid}/unlock", json={"password": "wrong", "confirm_text": T.LIVE_CONFIRM_TEXT}).status_code == 403
    assert logged_in.post(f"/api/trading/accounts/{lid}/unlock", json={"password": "StrongPass123", "confirm_text": "yes"}).status_code == 422
    ok = logged_in.post(f"/api/trading/accounts/{lid}/unlock", json={"password": "StrongPass123", "confirm_text": T.LIVE_CONFIRM_TEXT})
    assert ok.status_code == 200 and ok.json()["access_mode"] == "live_trading"
    # real trades are capped at $2 risk and need the watcher; paper mode doesn't allow them
    mode(logged_in, "approval")
    body = {"account_id": lid, "symbol": "BTC-USD", "side": "buy", "stop_loss": 49_000, "take_profit": 53_000}
    chk = logged_in.post("/api/trading/check", json=body).json()
    assert chk["passed"], chk["failed"]
    assert chk["size"]["risk_amount"] <= 2.0 and chk["money"] == "real"
    with SessionLocal() as db:
        db.execute(text("UPDATE connected_accounts SET last_sync_at = :t WHERE provider = 'mt5'"), {"t": NOW - timedelta(minutes=10)})
        db.commit()
    assert "Safety watcher on your PC is online" in logged_in.post("/api/trading/check", json=body).json()["failed"]
    # a strategy can never approve a real-money idea
    with SessionLocal() as db:
        db.execute(text("UPDATE connected_accounts SET last_sync_at = :t WHERE provider = 'mt5'"), {"t": NOW})
        db.commit()
        u = me(db)
        u.settings.operating_mode = "autonomous"
        p = T.create_proposal(db, u, account_id=lid, symbol="BTC-USD", side="buy", stop_loss=49_000, take_profit=53_000, source="strategy")
        db.commit()
        with pytest.raises(T.TradingError):
            T.approve(db, u, p, by="autonomous")


def test_caps_raising_needs_password(logged_in):
    r = logged_in.patch("/api/trading/caps", json={"live_max_risk_usd": 1, "live_daily_loss_usd": 3})
    assert r.status_code == 200
    assert logged_in.patch("/api/trading/caps", json={"live_max_risk_usd": 5, "live_daily_loss_usd": 10}).status_code == 403
    assert logged_in.patch("/api/trading/caps", json={"live_max_risk_usd": 5, "live_daily_loss_usd": 10,
                                                      "password": "StrongPass123"}).status_code == 200
    assert logged_in.patch("/api/trading/caps", json={"live_max_risk_usd": 50, "live_daily_loss_usd": 10,
                                                      "password": "StrongPass123"}).status_code == 422


# ------------------------------------------------------------------ strategies

RULES = {"direction": "long", "entry_long": {"all": [{"left": {"ind": "close"}, "op": "gt", "right": {"value": 1.10}}], "any": []},
         "entry_short": None, "exit_long": None, "exit_short": None, "stop": {"type": "percent", "value": 0.5},
         "target": {"type": "r_multiple", "value": 2}, "trailing": None, "max_bars": None}


def make_run(verdict="passed", rules=None):
    with SessionLocal() as db:
        u = me(db)
        run = BacktestRun(user_id=u.id, strategy_name="Break above 1.10", symbol="EURUSD", data_symbol="EURUSD", timeframe="1h",
                          settings={"rules": R.validate(rules or RULES)}, status="done", verdict=verdict)
        db.add(run)
        db.commit()
        return str(run.id)


def test_only_passed_strategies_can_switch_on(logged_in, market):
    acct = paper(logged_in)
    failed = make_run("failed")
    r = logged_in.post("/api/trading/strategies", json={"run_id": failed, "account_id": acct})
    assert r.status_code == 400 and "Passed" in r.json()["detail"]
    trailing = make_run(rules={**RULES, "trailing": {"type": "percent", "value": 1}})
    assert "trailing" in logged_in.post("/api/trading/strategies", json={"run_id": trailing, "account_id": acct}).json()["detail"]
    ok = make_run()
    assert logged_in.post("/api/trading/strategies", json={"run_id": ok, "account_id": acct}).status_code == 200
    s = logged_in.get("/api/trading/strategies").json()
    assert len(s["switched_on"]) == 1 and {t["id"] for t in s["passed_tests"]} == {ok, trailing}


def test_strategy_signal_becomes_an_idea_and_autonomous_places_it_on_paper(logged_in, market, monkeypatch):
    acct = paper(logged_in)
    mode(logged_in, "autonomous")
    run = make_run()
    logged_in.post("/api/trading/strategies", json={"run_id": run, "account_id": acct})
    base = NOW - timedelta(hours=40)
    candles = [{"time": (base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"), "open": 1.09, "high": 1.1, "low": 1.08,
                "close": 1.09 if i < 39 else 1.1005} for i in range(40)]
    monkeypatch.setattr(signals, "recent_candles", lambda db, s, tf, need, now=None: candles)
    monkeypatch.setattr(signals, "utcnow", lambda: NOW)
    with SessionLocal() as db:
        out = tick.run(db, None, now=NOW)
        assert out["strategies"] == 1
    ov = logged_in.get("/api/trading/overview").json()
    assert len(ov["open"]) == 1 and ov["open"][0]["money"] == "paper"
    first = ov["open"][0]
    assert first["stop_loss"] == pytest.approx(1.1 * 0.995, rel=1e-6)
    with SessionLocal() as db:
        p = db.get(TradeProposal, uuid.UUID(first["proposal_id"]))
        assert p.source == "strategy" and p.decided_by == "autonomous"
        # the same candle never makes a second idea
        tick.run(db, None, now=NOW + timedelta(minutes=5))
        assert db.scalar(select(text("count(*)")).select_from(TradeProposal)) == 1
    assert logged_in.get("/api/trading/strategies").json()["switched_on"][0]["last_note"].startswith("Signal")


def test_approval_mode_strategy_waits_for_the_tap(logged_in, market, monkeypatch):
    acct = paper(logged_in)
    mode(logged_in, "approval")
    logged_in.post("/api/trading/strategies", json={"run_id": make_run(), "account_id": acct})
    base = NOW - timedelta(hours=40)
    candles = [{"time": (base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"), "open": 1.09, "high": 1.1, "low": 1.08,
                "close": 1.1005} for i in range(40)]
    monkeypatch.setattr(signals, "recent_candles", lambda db, s, tf, need, now=None: candles)
    with SessionLocal() as db:
        tick.run(db, None, now=NOW)
    ov = logged_in.get("/api/trading/overview").json()
    assert ov["open"] == [] and len(ov["waiting"]) == 1 and ov["waiting"][0]["source"] == "strategy"


# ------------------------------------------------------------------ the public trade checker

def test_public_tick_runs_at_most_once_a_minute(client, market):
    first = client.get("/api/cron/trading-tick").json()
    second = client.get("/api/cron/trading-tick").json()
    assert first["ran"] is True and second == {"ran": False, "why": "too soon"}
