"""Phase 7: the gateway's spot trading actions against fake exchanges (no real exchange is called).
Checks: the stop-loss is placed AND read back; if it can't be, the coins are sold again; the size cap;
only USDT spot symbols; buy-only; and that only the listed trading endpoints are ever called."""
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
from mmgw import trade as trade_mod
from mmgw.main import app

client = TestClient(app)
ALLOWED = re.compile(r"/api/v3/(exchangeInfo|order|account|ticker/price)$|/v5/(market/instruments-info|market/tickers|order/create|"
                     r"order/cancel|order/realtime|order/history|account/wallet-balance)$|/api/v5/(public/instruments|market/ticker|"
                     r"trade/order|trade/order-algo|trade/cancel-algos|account/balance)$")


def seal(d):
    return base64.b64encode(SealedBox(PublicKey(PUBLIC_KEY)).encrypt(json.dumps(d).encode())).decode()


def call(payload):
    body = json.dumps(payload).encode()
    ts = str(int(time.time()))
    return client.post("/v1/trade", content=body, headers={"x-mm-timestamp": ts, "x-mm-signature": auth.sign("t" * 40, ts, body)})


def req(provider, **kw):
    creds = {"api_key": "K", "api_secret": "S", "passphrase": "P"}
    return {"provider": provider, "environment": "demo", "sealed": seal(creds), **kw}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    for mod in ("mmgw.brokers.bybit_trade", "mmgw.brokers.okx_trade"):
        monkeypatch.setattr(__import__(mod, fromlist=["time"]).time, "sleep", lambda s: None)


@pytest.fixture
def ex(monkeypatch):
    """A tiny fake exchange shared by the three providers. state['stop_fails'] makes stop placement fail."""
    state = {"orders": {}, "next": 100, "base": 0.0, "price": 50000.0, "seen": [], "stop_fails": False, "stop_status": None}
    real = httpx.Client

    def nid():
        state["next"] += 1
        return str(state["next"])

    def handler(r: httpx.Request):
        url = str(r.url)
        path = urlparse(url).path
        state["seen"].append((r.method, path))
        assert ALLOWED.search(path), f"endpoint not allowed: {r.method} {path}"
        assert "withdraw" not in url.lower() and "transfer" not in url.lower()
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        body = json.loads(r.content) if r.content else {}
        px = state["price"]
        # ---------------- Binance
        if path == "/api/v3/exchangeInfo":
            return httpx.Response(200, json={"symbols": [{"symbol": q["symbol"], "status": "TRADING", "orderTypes": ["MARKET", "STOP_LOSS"],
                                                          "filters": [{"filterType": "LOT_SIZE", "stepSize": "0.00001", "minQty": "0.00001"},
                                                                      {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
                                                                      {"filterType": "NOTIONAL", "minNotional": "5"}]}]})
        if path == "/api/v3/order" and r.method == "POST":
            if q["type"] == "MARKET" and q["side"] == "BUY":
                qty = round(float(q["quoteOrderQty"]) / px, 5)
                state["base"] += qty * 0.999  # the fee is taken in the coin bought
                return httpx.Response(200, json={"orderId": int(nid()), "executedQty": str(qty), "cummulativeQuoteQty": q["quoteOrderQty"],
                                                 "fills": [{"commission": str(qty * 0.001), "commissionAsset": "BTC"}]})
            if q["type"] == "MARKET" and q["side"] == "SELL":
                qty = float(q["quantity"])
                state["base"] -= qty
                return httpx.Response(200, json={"orderId": int(nid()), "executedQty": str(qty), "cummulativeQuoteQty": str(qty * px),
                                                 "fills": [{"commission": "0.05", "commissionAsset": "USDT"}]})
            if q["type"] == "STOP_LOSS":
                if state["stop_fails"]:
                    return httpx.Response(400, json={"code": -2010, "msg": "Stop price would trigger immediately."})
                oid = nid()
                state["orders"][oid] = "NEW"
                return httpx.Response(200, json={"orderId": int(oid)})
        if path == "/api/v3/order" and r.method == "GET":
            st = state["stop_status"] or state["orders"].get(q["orderId"])
            if not st:
                return httpx.Response(400, json={"code": -2013, "msg": "Order does not exist."})
            return httpx.Response(200, json={"status": st, "executedQty": "0.001", "cummulativeQuoteQty": "48"})
        if path == "/api/v3/order" and r.method == "DELETE":
            state["orders"][q["orderId"]] = "CANCELED"
            return httpx.Response(200, json={})
        if path == "/api/v3/account":
            return httpx.Response(200, json={"balances": [{"asset": "BTC", "free": str(state["base"]), "locked": "0"}]})
        if path == "/api/v3/ticker/price":
            return httpx.Response(200, json={"price": str(px)})
        # ---------------- Bybit
        ok = lambda res: httpx.Response(200, json={"retCode": 0, "retMsg": "OK", "result": res})  # noqa: E731
        if path == "/v5/market/instruments-info":
            return ok({"list": [{"status": "Trading", "lotSizeFilter": {"basePrecision": "0.00001", "minOrderQty": "0.00001", "minOrderAmt": "5"},
                                 "priceFilter": {"tickSize": "0.01"}}]})
        if path == "/v5/order/create":
            oid = nid()
            if body.get("orderFilter") == "tpslOrder":
                if state["stop_fails"]:
                    return httpx.Response(200, json={"retCode": 170131, "retMsg": "Insufficient balance."})
                state["orders"][oid] = {"orderStatus": "Untriggered"}
            elif body["side"] == "Buy":
                qty = round(float(body["qty"]) / px, 5)
                state["base"] += qty * 0.999
                state["orders"][oid] = {"orderStatus": "Filled", "cumExecQty": str(qty), "avgPrice": str(px), "cumExecFee": str(qty * 0.001)}
            else:
                qty = float(body["qty"])
                state["base"] -= qty
                state["orders"][oid] = {"orderStatus": "Filled", "cumExecQty": str(qty), "avgPrice": str(px), "cumExecFee": "0.05"}
            return ok({"orderId": oid})
        if path in ("/v5/order/realtime", "/v5/order/history"):
            o = state["orders"].get(q["orderId"])
            return ok({"list": [o] if o else []})
        if path == "/v5/order/cancel":
            state["orders"][body["orderId"]] = {"orderStatus": "Cancelled"}
            return ok({})
        if path == "/v5/market/tickers":
            return ok({"list": [{"lastPrice": str(px)}]})
        if path == "/v5/account/wallet-balance":
            return ok({"list": [{"coin": [{"coin": "BTC", "walletBalance": str(state["base"]), "locked": "0"}]}]})
        # ---------------- OKX
        okx = lambda data: httpx.Response(200, json={"code": "0", "msg": "", "data": data})  # noqa: E731
        assert r.headers.get("x-simulated-trading") == "1" or "okx" not in url
        if path == "/api/v5/public/instruments":
            return okx([{"state": "live", "lotSz": "0.00001", "minSz": "0.00001", "tickSz": "0.1"}])
        if path == "/api/v5/trade/order" and r.method == "POST":
            oid = nid()
            if body["side"] == "buy":
                qty = round(float(body["sz"]) / px, 5)
                state["base"] += qty * 0.999
                state["orders"][oid] = {"state": "filled", "accFillSz": str(qty), "avgPx": str(px), "fee": str(-qty * 0.001), "feeCcy": "BTC"}
            else:
                qty = float(body["sz"])
                state["base"] -= qty
                state["orders"][oid] = {"state": "filled", "accFillSz": str(qty), "avgPx": str(px), "fee": "-0.05", "feeCcy": "USDT"}
            return okx([{"ordId": oid}])
        if path == "/api/v5/trade/order" and r.method == "GET":
            return okx([state["orders"][q["ordId"]]])
        if path == "/api/v5/trade/order-algo" and r.method == "POST":
            if state["stop_fails"]:
                return httpx.Response(200, json={"code": "1", "msg": "", "data": [{"sMsg": "Trigger price too high"}]})
            aid = nid()
            state["orders"][aid] = {"state": "live"}
            return okx([{"algoId": aid}])
        if path == "/api/v5/trade/order-algo" and r.method == "GET":
            o = state["orders"].get(q["algoId"])
            return okx([o] if o else [])
        if path == "/api/v5/trade/cancel-algos":
            state["orders"][body[0]["algoId"]] = {"state": "canceled"}
            return okx([{}])
        if path == "/api/v5/market/ticker":
            return okx([{"last": str(px)}])
        if path == "/api/v5/account/balance":
            return okx([{"details": [{"ccy": "BTC", "availBal": str(state["base"])}]}])
        return httpx.Response(404, json={"msg": "not mocked"})

    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real(transport=httpx.MockTransport(handler)))
    return state


SYM = {"binance": "BTCUSDT", "bybit": "BTCUSDT", "okx": "BTC-USDT"}


@pytest.mark.parametrize("provider", ["binance", "bybit", "okx"])
def test_buy_then_stop_placed_and_confirmed(ex, provider):
    r = call(req(provider, action="open_protected", symbol=SYM[provider], quote_amount=100, stop_price=48000, client_id="mmabc")).json()
    assert r["ok"] and r["stop_confirmed"] is True and r["closed_again"] is False, r
    assert r["filled_qty"] == pytest.approx(0.002) and r["net_qty"] <= r["filled_qty"]
    assert r["stop_order_id"]
    # the stop was placed after the buy, and read back
    kinds = [p for _, p in ex["seen"]]
    assert kinds.index(next(p for p in kinds if "order" in p)) < len(kinds) - 1


@pytest.mark.parametrize("provider", ["binance", "bybit", "okx"])
def test_stop_fails_so_coins_are_sold_again(ex, provider):
    ex["stop_fails"] = True
    r = call(req(provider, action="open_protected", symbol=SYM[provider], quote_amount=100, stop_price=48000, client_id="mmabc")).json()
    assert r["ok"] and r["stop_confirmed"] is False and r["closed_again"] is True, r
    assert r["message"]
    assert ex["base"] == pytest.approx(0.0, abs=1e-4)


@pytest.mark.parametrize("provider", ["binance", "bybit", "okx"])
def test_close_cancels_stop_and_sells(ex, provider):
    o = call(req(provider, action="open_protected", symbol=SYM[provider], quote_amount=100, stop_price=48000, client_id="mmabc")).json()
    r = call(req(provider, action="close", symbol=SYM[provider], quantity=o["net_qty"], stop_order_id=o["stop_order_id"], client_id="mxabc")).json()
    assert r["ok"] and r["sold_qty"] == pytest.approx(o["net_qty"]) and r["avg_price"] == 50000
    st = call(req(provider, action="status", symbol=SYM[provider], stop_order_id=o["stop_order_id"])).json()
    assert st["stop_status"] == "cancelled" and st["free_base"] == pytest.approx(0, abs=1e-4)  # only rounding dust left


def test_status_reports_open_then_filled(ex):
    o = call(req("binance", action="open_protected", symbol="BTCUSDT", quote_amount=100, stop_price=48000, client_id="mmabc")).json()
    st = call(req("binance", action="status", symbol="BTCUSDT", stop_order_id=o["stop_order_id"])).json()
    assert st["stop_status"] == "open" and st["price"] == 50000
    ex["stop_status"] = "FILLED"
    st = call(req("binance", action="status", symbol="BTCUSDT", stop_order_id=o["stop_order_id"])).json()
    assert st["stop_status"] == "filled" and st["fill_price"] == 48000


def test_close_after_stop_already_filled_sells_nothing(ex):
    o = call(req("binance", action="open_protected", symbol="BTCUSDT", quote_amount=100, stop_price=48000, client_id="mmabc")).json()
    ex["stop_status"] = "FILLED"
    before = len(ex["seen"])
    r = call(req("binance", action="close", symbol="BTCUSDT", quantity=o["net_qty"], stop_order_id=o["stop_order_id"])).json()
    assert r["ok"] and "already" in r["message"]
    assert not any(m == "POST" for m, _ in ex["seen"][before:])


def test_size_cap_symbol_and_action_rules(ex, monkeypatch):
    monkeypatch.setenv("GATEWAY_MAX_ORDER_USDT", "200")
    r = call(req("binance", action="open_protected", symbol="BTCUSDT", quote_amount=500, stop_price=48000)).json()
    assert r["error"] == "too_big"
    assert call(req("binance", action="open_protected", symbol="BTCEUR", quote_amount=50, stop_price=1)).json()["error"] == "bad_request"
    assert call(req("binance", action="withdraw", symbol="BTCUSDT")).json()["error"] == "bad_request"
    assert call(req("binance", action="open_protected", symbol="BTCUSDT", quote_amount=50)).json()["error"] == "bad_request"
    assert ex["seen"] == []  # nothing reached the exchange


def test_too_small_order_refused_before_buying(ex):
    r = call(req("binance", action="open_protected", symbol="BTCUSDT", quote_amount=2, stop_price=48000)).json()
    assert r["ok"] is False and r["error"] == "too_small"
    assert not any(m == "POST" for m, _ in ex["seen"])


def test_stop_above_fill_price_sells_back(ex):
    r = call(req("binance", action="open_protected", symbol="BTCUSDT", quote_amount=100, stop_price=51000, client_id="mmabc")).json()
    assert r["stop_confirmed"] is False and r["closed_again"] is True and "below the stop" in r["message"]


def test_trade_needs_signature():
    assert client.post("/v1/trade", json={}).status_code == 401


def test_rounding_helpers():
    from decimal import Decimal
    assert trade_mod.floor_to("0.0019989", "0.00001") == Decimal("0.00199")
    assert trade_mod.round_to("48000.123", "0.1") == Decimal("48000.1")
    assert trade_mod.s(Decimal("1E-5")) == "0.00001"
