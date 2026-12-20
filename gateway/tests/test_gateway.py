import base64
import json
import re
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from nacl.public import PublicKey, SealedBox

from conftest import PUBLIC_KEY
from mmgw import auth
from mmgw.main import app

client = TestClient(app)


def seal(d):
    return base64.b64encode(SealedBox(PublicKey(PUBLIC_KEY)).encrypt(json.dumps(d).encode())).decode()


def call(payload, secret="t" * 40, ts=None):
    body = json.dumps(payload).encode()
    ts = ts or str(int(time.time()))
    return client.post("/v1/read", content=body, headers={"x-mm-timestamp": ts, "x-mm-signature": auth.sign(secret, ts, body)})


@pytest.fixture
def fake(monkeypatch):
    """Route every outgoing broker request to a handler; record calls; refuse anything but GET."""
    routes: dict[str, object] = {}
    seen: list[httpx.Request] = []
    real = httpx.Client

    def handler(req: httpx.Request):
        seen.append(req)
        assert req.method == "GET", "gateway must only read"
        for pattern, resp in routes.items():
            if re.search(pattern, str(req.url)):
                r = resp(req) if callable(resp) else resp
                if isinstance(r, httpx.Response):
                    return r
                return httpx.Response(200, json=r)
        return httpx.Response(404, json={"code": -1, "msg": "not mocked"})

    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real(transport=httpx.MockTransport(handler)))
    return routes, seen


def test_health_reports_ready():
    r = client.get("/health").json()
    assert r["ok"] and len(r["key_id"]) == 8


def test_unsigned_old_or_wrong_signatures_refused():
    assert client.post("/v1/read", json={}).status_code == 401
    assert call({"provider": "okx"}, secret="x" * 40).status_code == 401
    assert call({"provider": "okx"}, ts=str(int(time.time()) - 300)).status_code == 401


def test_bad_request_and_unopenable_key():
    assert call({"provider": "kraken", "environment": "live", "sealed": "x"}).status_code == 400
    r = call({"provider": "okx", "environment": "live", "sealed": base64.b64encode(b"junk" * 20).decode()}).json()
    assert r == {"ok": False, "error": "cannot_open", "message": r["message"]}


BINANCE_ACCT = {"uid": 123456789, "canTrade": False, "balances": [
    {"asset": "BTC", "free": "0.5", "locked": "0"}, {"asset": "USDT", "free": "1000", "locked": "50"},
    {"asset": "NOPRICE", "free": "3", "locked": "0"}]}


def binance_routes(routes, withdraw=False):
    routes[r"/api/v3/account"] = BINANCE_ACCT
    routes[r"apiRestrictions"] = {"enableReading": True, "enableWithdrawals": withdraw, "enableSpotAndMarginTrading": False,
                                  "enableFutures": True, "ipRestrict": False}
    routes[r"/api/v3/ticker/price"] = [{"symbol": "BTCUSDT", "price": "60000"}]
    routes[r"/api/v3/openOrders"] = []
    routes[r"/fapi/v3/account"] = {"totalMarginBalance": "500", "availableBalance": "300", "totalInitialMargin": "200",
                                   "totalUnrealizedProfit": "25", "positions": [
                                       {"symbol": "ETHUSDT", "positionAmt": "-2", "entryPrice": "3000", "notional": "-5900", "unrealizedProfit": "100"},
                                       {"symbol": "SOLUSDT", "positionAmt": "0"}]}
    routes[r"/fapi/v1/openOrders"] = [{"orderId": 9, "symbol": "ETHUSDT", "side": "BUY", "type": "STOP_MARKET", "closePosition": True,
                                       "origQty": "0", "price": "0", "stopPrice": "3100", "time": 1700000000000}]
    routes[r"/fapi/v1/income"] = [{"tranId": 5, "time": 1700000000000, "symbol": "ETHUSDT", "income": "-12.5", "asset": "USDT"}]
    routes[r"/api/v3/myTrades"] = [{"id": 77, "isBuyer": True, "qty": "0.5", "price": "58000", "commission": "0.0005",
                                    "commissionAsset": "BTC", "time": 1700000000000}]


def test_binance_live_read_normalised(fake):
    routes, seen = fake
    binance_routes(routes)
    r = call({"provider": "binance", "environment": "live", "sealed": seal({"api_key": "K", "api_secret": "S"})}).json()
    assert r["ok"], r
    d = r["data"]
    assert d["account_ref"] == 123456789 and d["currency"] == "USDT"
    assert d["equity"] == round(0.5 * 60000 + 1050 + 500, 2)
    assert d["permissions"]["withdraw"] is False and d["permissions"]["trade"] is False
    pos = d["positions"]
    assert len(pos) == 1 and pos[0]["side"] == "short" and pos[0]["stop_loss"] == 3100 and pos[0]["mark_price"] == 2950
    assert any("NOPRICE" in s for s in d["sections_failed"])
    assert {t["id"] for t in d["trades"]} == {"pnl-5-1700000000000", "spot-77"}
    # signed requests carry a signature, and the key travels only in the header
    signed = [q for q in seen if "/api/v3/account" in str(q.url)][0]
    assert "signature" in parse_qs(urlparse(str(signed.url)).query) and signed.headers["X-MBX-APIKEY"] == "K"
    assert all("S" not in str(q.url).split("signature=")[0].split("?")[-1].split("&") for q in seen)


def test_binance_key_that_can_withdraw_is_refused_before_reading(fake):
    routes, seen = fake
    binance_routes(routes, withdraw=True)
    r = call({"provider": "binance", "environment": "live", "sealed": seal({"api_key": "K", "api_secret": "S"})}).json()
    assert r["ok"] is False and r["error"] == "withdraw_enabled"
    assert not any("fapi" in str(q.url) or "openOrders" in str(q.url) for q in seen)


def test_binance_demo_falls_back_to_old_testnet(fake):
    routes, seen = fake
    routes[r"demo-api\.binance\.com"] = httpx.Response(401, json={"code": -2015, "msg": "Invalid API-key"})
    binance_routes(routes)
    r = call({"provider": "binance", "environment": "demo", "sealed": seal({"api_key": "K", "api_secret": "S"})}).json()
    assert r["ok"] and any("testnet.binance.vision" in str(q.url) for q in seen)
    assert not any("apiRestrictions" in str(q.url) for q in seen)


def test_binance_bad_key_message(fake):
    routes, _ = fake
    routes[r"/api/v3/account"] = httpx.Response(401, json={"code": -2015, "msg": "Invalid API-key"})
    r = call({"provider": "binance", "environment": "live", "sealed": seal({"api_key": "K", "api_secret": "S"})}).json()
    assert r["error"] == "bad_key" and "live" in r["message"]


def bybit_ok(result):
    return {"retCode": 0, "retMsg": "OK", "result": result}


def test_bybit_read_and_withdraw_refusal(fake):
    routes, seen = fake
    routes[r"query-api"] = bybit_ok({"readOnly": 1, "userID": 55511122, "ips": ["*"],
                                     "permissions": {"ContractTrade": [], "Spot": [], "Wallet": ["AccountTransfer"]}})
    routes[r"wallet-balance"] = bybit_ok({"list": [{"totalEquity": "1234.5", "totalAvailableBalance": "1000", "totalInitialMargin": "100",
                                                    "totalPerpUPL": "-5", "coin": [{"coin": "USDT", "walletBalance": "1200", "locked": "0", "usdValue": "1200"}]}]})
    routes[r"position/list.*settleCoin=USDT"] = bybit_ok({"list": [{"symbol": "BTCUSDT", "side": "Buy", "size": "0.01", "avgPrice": "60000",
                                                                    "markPrice": "59500", "unrealisedPnl": "-5", "leverage": "3", "stopLoss": "", "takeProfit": "0"}]})
    routes[r"position/list"] = bybit_ok({"list": []})
    routes[r"order/realtime"] = bybit_ok({"list": []})
    routes[r"execution/list"] = bybit_ok({"list": [{"execId": "e1", "symbol": "BTCUSDT", "side": "Buy", "execQty": "0.01", "execPrice": "60000",
                                                    "execFee": "0.3", "feeCurrency": "USDT", "execTime": "1700000000000", "execType": "Trade"}]})
    routes[r"closed-pnl"] = bybit_ok({"list": []})
    r = call({"provider": "bybit", "environment": "live", "sealed": seal({"api_key": "K", "api_secret": "S"})}).json()
    assert r["ok"], r
    d = r["data"]
    assert d["equity"] == 1234.5 and d["permissions"]["read_only_key"] and not d["permissions"]["trade"]
    assert d["positions"][0]["stop_loss"] is None and d["positions"][0]["side"] == "long"
    assert len([t for t in d["trades"] if t["symbol"] == "BTCUSDT"]) == 2  # linear + spot mocks share the route
    q = [x for x in seen if "query-api" in str(x.url)][0]
    assert q.headers["X-BAPI-API-KEY"] == "K" and len(q.headers["X-BAPI-SIGN"]) == 64

    routes[r"query-api"] = bybit_ok({"readOnly": 0, "userID": 1, "permissions": {"Wallet": ["AccountTransfer", "Withdraw"]}})
    r = call({"provider": "bybit", "environment": "live", "sealed": seal({"api_key": "K", "api_secret": "S"})}).json()
    assert r["error"] == "withdraw_enabled"


def okx_ok(data):
    return {"code": "0", "msg": "", "data": data}


def test_okx_read_needs_passphrase_and_sends_demo_header(fake):
    routes, seen = fake
    r = call({"provider": "okx", "environment": "demo", "sealed": seal({"api_key": "K", "api_secret": "S"})}).json()
    assert r["error"] == "bad_key" and "passphrase" in r["message"]

    routes[r"account/config"] = okx_ok([{"uid": "998877", "perm": "read_only"}])
    routes[r"account/balance"] = okx_ok([{"totalEq": "2000", "imr": "50", "upl": "10", "details": [
        {"ccy": "USDT", "eq": "1500", "availBal": "1400", "availEq": "1400", "frozenBal": "100", "eqUsd": "1500"}]}])
    routes[r"account/positions"] = okx_ok([{"instId": "BTC-USDT-SWAP", "pos": "1", "posSide": "net", "avgPx": "60000", "markPx": "61000",
                                            "upl": "10", "lever": "5", "instType": "SWAP", "closeOrderAlgo": [{"slTriggerPx": "58000"}]}])
    routes[r"orders-algo-pending"] = okx_ok([])
    routes[r"orders-pending"] = okx_ok([])
    routes[r"trade/fills"] = okx_ok([{"instId": "BTC-USDT-SWAP", "tradeId": "1", "side": "buy", "fillSz": "1", "fillPx": "60000",
                                      "fee": "-0.6", "feeCcy": "USDT", "fillPnl": "0", "ts": "1700000000000"}])
    r = call({"provider": "okx", "environment": "demo", "sealed": seal({"api_key": "K", "api_secret": "S", "passphrase": "P"})}).json()
    assert r["ok"], r
    d = r["data"]
    assert d["equity"] == 2000 and d["available"] == 1400 and d["positions"][0]["stop_loss"] == 58000
    assert d["trades"][0]["fee"] == 0.6
    assert all(q.headers.get("x-simulated-trading") == "1" for q in seen)

    routes[r"account/config"] = okx_ok([{"uid": "1", "perm": "read_only,trade,withdraw"}])
    r = call({"provider": "okx", "environment": "live", "sealed": seal({"api_key": "K", "api_secret": "S", "passphrase": "P"})}).json()
    assert r["error"] == "withdraw_enabled"


def test_network_failure_gives_clean_message(fake):
    routes, _ = fake

    def boom(req):
        raise httpx.ConnectError("down")
    routes[r"."] = boom
    r = call({"provider": "okx", "environment": "live", "sealed": seal({"api_key": "K", "api_secret": "S", "passphrase": "P"})}).json()
    assert r["error"] == "unreachable" and "K" not in r["message"].replace("OK", "")
