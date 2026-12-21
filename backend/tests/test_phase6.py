"""Phase 6: broker connections — sealed keys, the Frankfurt gateway, withdrawal refusal, syncing,
reconciliation, the MT5 connector, the paper account, the portfolio view, AI tools and isolation."""
import base64
import copy
import os
import sys

import httpx
import pytest
from fastapi.testclient import TestClient
from nacl.public import PrivateKey
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.ai.tools import ToolContext, run_tool
from app.brokers import gateway as gw_client
from app.brokers import service
from app.core.config import get_settings
from app.core.db import SessionLocal, engine as db_engine
from app.models import ConnectedAccount, EncryptedCredential, User
from tests.conftest import HEADERS, register

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "gateway"))
SK = PrivateKey.generate()
SECRET = "s" * 48
os.environ["GATEWAY_PRIVATE_KEY"] = base64.b64encode(bytes(SK)).decode()
os.environ["GATEWAY_SECRET"] = SECRET
from mmgw import main as gw_main  # noqa: E402

API_SECRET = "SuperSecretValue-9f8e7d6c5b4a"


@pytest.fixture(autouse=True)
def clean():
    yield
    with db_engine.begin() as c:
        c.execute(text("TRUNCATE connected_accounts CASCADE"))


@pytest.fixture
def gw(monkeypatch):
    """Wire the main app to the real gateway code (in-process) with fake exchange readers."""
    s = get_settings()
    monkeypatch.setattr(s, "gateway_url", "https://gw.test")
    monkeypatch.setattr(s, "gateway_secret", SECRET)
    monkeypatch.setattr(s, "gateway_public_key", base64.b64encode(bytes(SK.public_key)).decode())
    gclient = TestClient(gw_main.app)
    state = {"calls": [], "data": sample_data(), "error": None}

    def post(url, content, headers, timeout):
        return gclient.post(url.replace("https://gw.test", ""), content=content, headers=headers)
    monkeypatch.setattr(gw_client.httpx, "post", post)

    def fake_reader(creds, env, include_trades=True):
        state["calls"].append((creds, env))
        if state["error"]:
            raise state["error"]
        return copy.deepcopy(state["data"])
    for p in ("binance", "bybit", "okx"):
        monkeypatch.setitem(gw_main.READERS, p, fake_reader)
    return state


def sample_data(withdraw=False, trade=False):
    return {"account_ref": 123456789, "currency": "USDT",
            "permissions": {"read": True, "trade": trade, "withdraw": withdraw},
            "equity": 2500.0, "available": 1800.0, "margin_used": 200.0, "unrealized_pl": -12.5,
            "balances": [{"asset": "BTC", "free": 0.01, "locked": 0, "value": 600.0, "wallet": "spot"},
                         {"asset": "USDT", "free": 1900, "locked": 0, "value": 1900.0, "wallet": "spot"}],
            "positions": [{"symbol": "ETHUSDT", "side": "short", "quantity": 0.1, "entry_price": 3000, "mark_price": 3100,
                           "unrealized_pl": -10, "leverage": 2, "stop_loss": None, "take_profit": None, "wallet": "futures"}],
            "open_orders": [], "sections_failed": [],
            "trades": [{"id": "spot-1", "symbol": "BTCUSDT", "side": "buy", "quantity": 0.01, "price": 59000, "fee": 0.00001,
                        "fee_currency": "BTC", "realized_pl": None, "pl_currency": None, "executed_at": "2026-12-01T10:00:00Z", "kind": "trade"},
                       {"id": "pnl-9", "symbol": "ETHUSDT", "side": "close", "quantity": 0, "price": 0, "fee": None,
                        "fee_currency": None, "realized_pl": 42.0, "pl_currency": "USDT", "executed_at": "2026-12-02T10:00:00Z", "kind": "trade"}]}


def new_conn(c, provider="binance", env="live", label="My Binance"):
    r = c.post("/api/connections", json={"provider": provider, "environment": env, "label": label})
    assert r.status_code == 200, r.text
    return r.json()


def add_keys(c, aid, **extra):
    return c.post(f"/api/connections/{aid}/keys", json={"api_key": "AKEY-1234-abcd", "api_secret": API_SECRET, **extra})


# ---------------------------------------------------------------- paper

def test_paper_account_is_ready_at_once_and_can_be_reset(logged_in):
    a = new_conn(logged_in, "paper", "live", "Practice")["account"]
    assert a["status"] == "connected" and a["environment"] == "demo" and a["access_mode"] == "paper"
    p = logged_in.get("/api/portfolio").json()
    assert p["totals"]["equity"] == 10000 and p["paper_equity"] == 10000 and p["real_money_equity"] == 0
    r = logged_in.post(f"/api/connections/{a['id']}/paper-reset", json={"balance": 500})
    assert r.json()["account"]["summary"]["equity"] == 500


# ---------------------------------------------------------------- exchange keys

def test_exchange_needs_the_gateway(logged_in):
    r = logged_in.post("/api/connections", json={"provider": "binance", "environment": "live"})
    assert r.status_code == 503 and "gateway" in r.json()["detail"]


def test_key_is_sealed_checked_and_never_stored_in_plain_text(logged_in, gw):
    aid = new_conn(logged_in)["account"]["id"]
    r = add_keys(logged_in, aid).json()
    assert r["ok"] and r["account"]["status"] == "connected"
    assert r["account"]["account_ref"] == "••••6789" and r["account"]["summary"]["equity"] == 2500
    assert gw["calls"][0] == ({"api_key": "AKEY-1234-abcd", "api_secret": API_SECRET}, "live")
    with db_engine.connect() as c:
        dump = " ".join(str(row) for t in ("encrypted_credentials", "connected_accounts", "audit_events", "portfolio_snapshots")
                        for row in c.execute(text(f"SELECT * FROM {t}")))
    assert API_SECRET not in dump and "AKEY-1234-abcd" not in dump and "…abcd" in dump
    listing = logged_in.get("/api/connections").json()
    assert listing["accounts"][0]["key_hint"] == "…abcd" and API_SECRET not in str(listing)
    # the main app has only the public key: there is no way to open a sealed key here
    from app.brokers import vault
    # (the only private key the backend may hold is the Web Push signing key, which can't open broker keys)
    names = [k.upper() for k in get_settings().model_dump()]
    assert not hasattr(vault, "open_sealed") and [k for k in names if "PRIVATE" in k] == ["VAPID_PRIVATE_KEY"]


def test_key_that_can_withdraw_is_refused_and_not_kept(logged_in, gw):
    gw["data"] = sample_data(withdraw=True)
    aid = new_conn(logged_in)["account"]["id"]
    r = add_keys(logged_in, aid).json()
    assert r["ok"] is False and r["error"] == "withdraw_enabled" and "WITHDRAW" in r["message"]
    with SessionLocal() as db:
        assert db.get(EncryptedCredential, service.uuid.UUID(aid)) is None
    assert r["account"]["status"] == "error"


def test_withdrawal_switched_on_later_deletes_the_key(logged_in, gw):
    aid = new_conn(logged_in)["account"]["id"]
    add_keys(logged_in, aid)
    gw["data"] = sample_data(withdraw=True)
    with SessionLocal() as db:
        db.execute(text("UPDATE connected_accounts SET last_sync_at = now() - interval '5 minutes'"))
        db.commit()
    r = logged_in.post(f"/api/connections/{aid}/sync").json()
    assert r["ok"] is False and "deleted" in r["message"]
    with SessionLocal() as db:
        assert db.get(EncryptedCredential, service.uuid.UUID(aid)) is None


def test_wrong_key_is_not_kept(logged_in, gw):
    from mmgw.common import BrokerError
    gw["error"] = BrokerError("bad_key", "Binance did not accept this key.")
    aid = new_conn(logged_in)["account"]["id"]
    r = add_keys(logged_in, aid).json()
    assert r["ok"] is False and r["account"]["status"] == "awaiting_credentials"
    assert logged_in.get("/api/connections").json()["accounts"][0]["key_hint"] is None


def test_okx_needs_passphrase(logged_in, gw):
    aid = new_conn(logged_in, "okx")["account"]["id"]
    assert add_keys(logged_in, aid).status_code == 400
    assert add_keys(logged_in, aid, passphrase="pp").json()["ok"]
    assert gw["calls"][0][0]["passphrase"] == "pp"


def test_trade_permission_gives_a_warning_but_stays_read_only(logged_in, gw):
    gw["data"] = sample_data(trade=True)
    aid = new_conn(logged_in)["account"]["id"]
    r = add_keys(logged_in, aid).json()
    assert r["ok"] and r["account"]["access_mode"] == "read_only" and any("place trades" in w for w in r["warnings"])


def test_sync_reconciles_dedupes_history_and_is_rate_limited(logged_in, gw):
    aid = new_conn(logged_in)["account"]["id"]
    add_keys(logged_in, aid)
    assert "Already up to date" in logged_in.post(f"/api/connections/{aid}/sync").json()["message"]
    gw["data"]["positions"] = [{"symbol": "SOLUSDT", "side": "long", "quantity": 1, "entry_price": 100, "mark_price": 110,
                                "unrealized_pl": 10, "stop_loss": 90, "take_profit": None, "wallet": "futures"}]
    with SessionLocal() as db:
        db.execute(text("UPDATE connected_accounts SET last_sync_at = now() - interval '5 minutes'"))
        db.commit()
    assert logged_in.post(f"/api/connections/{aid}/sync").json()["ok"]
    p = logged_in.get("/api/portfolio").json()
    checks = p["accounts"][0]["checks"]
    assert checks["opened"] == ["SOLUSDT"] and checks["closed"] == ["ETHUSDT"] and checks["positions_without_stop"] == []
    h = logged_in.get("/api/portfolio/history").json()["trades"]
    assert len(h) == 2  # same fills twice → stored once
    assert p["real_money_equity"] == 2500 and p["positions"][0]["notional_usd"] == 110


def test_position_without_stop_is_flagged(logged_in, gw):
    aid = new_conn(logged_in)["account"]["id"]
    add_keys(logged_in, aid)
    issues = logged_in.get("/api/portfolio").json()["issues"]
    assert any("no stop-loss" in i and "ETHUSDT" in i for i in issues)


def test_accounts_are_private_to_their_owner(client, gw):
    register(client, "a@example.com")
    aid = new_conn(client)["account"]["id"]
    add_keys(client, aid)
    client.post("/api/auth/logout")
    client.cookies.clear()
    register(client, "b@example.com")
    for call in (lambda: client.post(f"/api/connections/{aid}/sync"), lambda: client.delete(f"/api/connections/{aid}"),
                 lambda: client.post(f"/api/connections/{aid}/keys", json={"api_key": "x" * 10, "api_secret": "y" * 10}),
                 lambda: client.get(f"/api/portfolio/history?account_id={aid}")):
        assert call().status_code == 404
    assert client.get("/api/connections").json()["accounts"] == []
    assert client.get("/api/portfolio").json()["totals"]["equity"] == 0


def test_remove_deletes_the_sealed_key(logged_in, gw):
    aid = new_conn(logged_in)["account"]["id"]
    add_keys(logged_in, aid)
    assert logged_in.delete(f"/api/connections/{aid}").json()["ok"]
    with SessionLocal() as db:
        assert db.query(EncryptedCredential).count() == 0
        assert db.execute(text("SELECT count(*) FROM audit_events WHERE action='connection_removed'")).scalar() == 1


def test_pause_stops_syncing(logged_in, gw):
    aid = new_conn(logged_in)["account"]["id"]
    add_keys(logged_in, aid)
    logged_in.patch(f"/api/connections/{aid}", json={"paused": True})
    assert logged_in.post(f"/api/connections/{aid}/sync").status_code == 400
    assert logged_in.patch(f"/api/connections/{aid}", json={"paused": False}).json()["account"]["status"] == "connected"


def test_live_trading_mode_cannot_be_stored_in_phase_6(logged_in):
    new_conn(logged_in, "paper")
    with pytest.raises(IntegrityError):
        with db_engine.begin() as c:
            c.execute(text("UPDATE connected_accounts SET access_mode='live_trading'"))


# ---------------------------------------------------------------- MT5 connector

def mt5_payload(trade_mode=0, deals=None, currency="USD"):
    return {"connector_version": "1.0", "account": {"login": 51234567, "server": "Broker-Demo", "company": "Broker Ltd",
            "currency": currency, "balance": 1000, "equity": 1010.5, "margin": 50, "margin_free": 960.5, "profit": 10.5,
            "leverage": 100, "trade_mode": trade_mode, "trade_allowed": True},
            "positions": [{"ticket": 11, "symbol": "EURUSD", "type": 0, "volume": 0.1, "price_open": 1.08, "price_current": 1.081,
                           "sl": 1.075, "tp": 0, "profit": 10.0, "swap": 0.5}],
            "orders": [{"ticket": 12, "symbol": "XAUUSD", "type": 2, "volume_current": 0.01, "price_open": 2000.0, "sl": 1990.0, "time_setup": 1700000000}],
            "deals": deals if deals is not None else [
                {"ticket": 1, "symbol": "", "type": 2, "entry": 0, "volume": 0, "price": 0, "profit": 1000.0, "time": 1700000000},
                {"ticket": 2, "symbol": "GBPUSD", "type": 1, "entry": 1, "volume": 0.1, "price": 1.27, "commission": -0.7,
                 "swap": -0.2, "profit": 15.0, "time": 1700003600}]}


def test_mt5_connector_flow(logged_in):
    created = new_conn(logged_in, "mt5", "demo", "MT5 demo")
    token, aid = created["connector_token"], created["account"]["id"]
    assert token.startswith("mmc_") and created["account"]["status"] == "awaiting_connector"
    assert token not in str(logged_in.get("/api/connections").json())
    raw = TestClient(logged_in.app)  # the connector is not a browser: no cookie, no x-mm-client header
    assert raw.post("/api/connector/mt5/push", json=mt5_payload()).status_code == 401
    assert raw.post("/api/connector/mt5/push", json=mt5_payload(), headers={"authorization": "Bearer mmc_wrong"}).status_code == 401
    r = raw.post("/api/connector/mt5/push", json=mt5_payload(), headers={"authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    assert raw.post("/api/connector/mt5/push", json=mt5_payload(), headers={"authorization": f"Bearer {token}"}).status_code == 429
    acct = logged_in.get("/api/portfolio").json()["accounts"][0]
    assert acct["warnings"] == []  # trade_allowed in MT5 is the terminal's switch, not a key permission
    assert acct["status"] == "connected" and acct["account_ref"] == "••••4567" and acct["server"] == "Broker-Demo"
    assert acct["summary"]["equity"] == 1010.5 and acct["positions"][0]["stop_loss"] == 1.075
    assert acct["open_orders"][0]["type"] == "buy_limit"
    hist = {t["kind"]: t for t in logged_in.get("/api/portfolio/history").json()["trades"]}
    assert hist["deposit"]["realized_pl"] is None  # a deposit is never profit
    assert hist["trade"]["realized_pl"] == 14.8 and hist["trade"]["fee"] == 0.7
    # a new code replaces the old one
    new = logged_in.post(f"/api/connections/{aid}/connector-token").json()["connector_token"]
    assert raw.post("/api/connector/mt5/push", json=mt5_payload(), headers={"authorization": f"Bearer {token}"}).status_code == 401
    assert new != token


def test_mt5_real_account_pushed_into_demo_connection_is_refused(logged_in):
    token = new_conn(logged_in, "mt5", "demo")["connector_token"]
    raw = TestClient(logged_in.app)
    r = raw.post("/api/connector/mt5/push", json=mt5_payload(trade_mode=2), headers={"authorization": f"Bearer {token}"}).json()
    assert r["ok"] is False and "REAL" in r["message"]
    assert logged_in.get("/api/portfolio").json()["accounts"][0]["summary"] is None


def test_mt5_other_currency_converted_or_left_out(logged_in, monkeypatch):
    from app.market import service as market
    token = new_conn(logged_in, "mt5", "demo")["connector_token"]
    TestClient(logged_in.app).post("/api/connector/mt5/push", json=mt5_payload(currency="EUR"), headers={"authorization": f"Bearer {token}"})
    monkeypatch.setattr(market, "get_quote", lambda db, s: {"price": 1.1} if s == "EURUSD" else {})
    assert logged_in.get("/api/portfolio").json()["totals"]["equity"] == round(1010.5 * 1.1, 2)

    def down(db, s):
        raise RuntimeError("no data")
    monkeypatch.setattr(market, "get_quote", down)
    p = logged_in.get("/api/portfolio").json()
    assert p["totals"]["equity"] == 0 and "EUR" in p["left_out_of_total"][0]


# ---------------------------------------------------------------- AI tools

def test_ai_tools_read_real_portfolio_without_secrets(logged_in, gw):
    aid = new_conn(logged_in)["account"]["id"]
    add_keys(logged_in, aid)
    with SessionLocal() as db:
        user = db.query(User).first()
        ctx = ToolContext(db=db, user=user)
        p = run_tool(ctx, "get_portfolio", {})
        assert p["data_available"] and p["total_equity"] == 2500 and p["real_money_equity"] == 2500
        assert API_SECRET not in str(p) and "123456789" not in str(p)
        t = run_tool(ctx, "get_trade_records", {"symbol": "eth"})
        assert t["data_available"] and t["realised_pl_in_these_rows"] == {"USDT": 42.0}
        db.execute(text("UPDATE connected_accounts SET last_sync_at = now() - interval '5 minutes'"))
        db.commit()
        s = run_tool(ctx, "sync_my_accounts", {})
        assert s["synced"][0]["ok"] and len(gw["calls"]) == 2
        st = run_tool(ctx, "get_platform_status", {})
        assert st["connected_broker_accounts"] == 1 and st["current_phase"] == 7


def test_gateway_check_proves_the_path_with_a_fake_key(logged_in, gw, monkeypatch):
    from mmgw.common import BrokerError
    gw["error"] = BrokerError("bad_key", "not accepted")
    monkeypatch.setattr(gw_client, "health", lambda: TestClient(gw_main.app).get("/health").json())
    r = logged_in.get("/api/connections/gateway-check").json()
    assert r["ok"] and r["keys_match"] and set(r["exchanges"]) == {"binance", "bybit", "okx"}
    assert all(c[0]["api_key"].startswith("mmcheck") for c in gw["calls"])
    gw["error"] = None  # a fake key that "works" would mean something is wrong
    assert logged_in.get("/api/connections/gateway-check").json()["ok"] is False
