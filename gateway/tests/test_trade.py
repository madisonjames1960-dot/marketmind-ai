"""Order placement: every position gets a stop at the exchange, verified, or is closed at once."""
import json
import re
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from mmgw import auth, trade
from mmgw.main import app
from test_gateway import seal

client = TestClient(app)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(trade, "VERIFY_WAIT", 0)


@pytest.fixture
def ex(monkeypatch):
    routes: list = []
    seen: list[httpx.Request] = []
    real = httpx.Client

    def handler(req):
        seen.append(req)
        for method, pattern, resp in routes:
            if req.method == method and re.search(pattern, str(req.url)):
                r = resp(req) if callable(resp) else resp
                return r if isinstance(r, httpx.Response) else httpx.Response(200, json=r)
        return httpx.Response(404, json={"code": -1, "msg": f"not mocked {req.method} {req.url}"})

    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real(transport=httpx.MockTransport(handler)))
    return routes, seen


def order(provider, env="demo", **o):
    base = {"action": "open", "symbol": "BTCUSDT", "side": "buy", "quantity": 0.0123, "ref_price": 60000,
            "stop_loss": 59000, "take_profit": 62000, "client_order_id": "mm0123456789abcdef0123456789ab"}
    base.update(o)
    creds = {"api_key": "K", "api_secret": "S", "passphrase": "P"}
    body = json.dumps({"provider": provider, "environment": env, "sealed": seal(creds), "order": base}).encode()
    ts = str(int(time.time()))
    return client.post("/v1/order", content=body, headers={"x-mm-timestamp": ts, "x-mm-signature": auth.sign("t" * 40, ts, body)})


def test_stop_on_wrong_side_is_refused_by_the_gateway_itself():
    assert order("binance", stop_loss=61000).status_code == 400
    assert order("bybit", side="sell", stop_loss=59000, take_profit=58000).status_code == 400
    assert order("okx", client_order_id="bad id!").status_code == 400


def binance_base(routes, stops_after_place=True):
    state = {"placed_stop": False}
    routes += [
        ("GET", r"/fapi/v3/balance", []),
        ("GET", r"/fapi/v1/exchangeInfo", {"symbols": [{"symbol": "BTCUSDT", "status": "TRADING", "filters": [
            {"filterType": "MARKET_LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
            {"filterType": "MIN_NOTIONAL", "notional": "5"}, {"filterType": "PRICE_FILTER", "tickSize": "0.10"}]}]}),
        ("POST", r"/fapi/v1/marginType", httpx.Response(400, json={"code": -4046, "msg": "No need to change margin type."})),
        ("POST", r"/fapi/v1/leverage", {"leverage": 1}),
        ("POST", r"/fapi/v1/algoOrder", lambda r: state.update(placed_stop=True) or {"algoId": 7}),
        ("POST", r"/fapi/v1/order", lambda r: {"orderId": 99, "executedQty": "0.012", "avgPrice": "60010"} if "MARKET" in str(r.url) else {"orderId": 5}),
        ("GET", r"/fapi/v1/openAlgoOrders", lambda r: [{"orderType": "STOP_MARKET", "triggerPrice": "59000", "algoId": 7}]
            if state["placed_stop"] and stops_after_place else []),
        ("GET", r"/fapi/v1/openOrders", []),
        ("GET", r"/fapi/v3/positionRisk", [{"positionAmt": "0.012"}]),
        ("DELETE", r"/fapi/v1/", {}),
    ]
    return state


def test_binance_open_rounds_down_places_stop_and_verifies(ex):
    routes, seen = ex
    binance_base(routes)
    r = order("binance").json()
    assert r["ok"] and r["result"]["stop_verified"] and r["result"]["filled_qty"] == 0.012
    market = [q for q in seen if q.method == "POST" and "type=MARKET" in str(q.url)][0]
    assert "quantity=0.012&" in str(market.url) and "reduceOnly" not in str(market.url)
    lev = [q for q in seen if "/fapi/v1/leverage" in str(q.url)][0]
    assert "leverage=1" in str(lev.url)
    assert any("STOP_MARKET" in str(q.url) and "closePosition=true" in str(q.url) for q in seen)
    assert not any("withdraw" in str(q.url).lower() or "transfer" in str(q.url).lower() for q in seen)


def test_binance_unverified_stop_closes_position_at_once(ex):
    routes, seen = ex
    binance_base(routes, stops_after_place=False)
    r = order("binance").json()
    assert r["ok"] and r["result"]["stop_verified"] is False and r["result"]["closed_for_safety"] is True
    assert any("reduceOnly=true" in str(q.url) for q in seen)


def test_binance_too_small(ex):
    routes, _ = ex
    binance_base(routes)
    r = order("binance", quantity=0.0004).json()
    assert r["error"] == "too_small"


def bybit_ok(x):
    return {"retCode": 0, "retMsg": "OK", "result": x}


def test_bybit_open_with_attached_stop(ex):
    routes, seen = ex
    routes += [("GET", r"query-api", bybit_ok({"readOnly": 0})),
               ("GET", r"instruments-info", bybit_ok({"list": [{"status": "Trading", "lotSizeFilter": {"qtyStep": "0.001", "minOrderQty": "0.001", "minNotionalValue": "5"},
                                                                "priceFilter": {"tickSize": "0.10"}}]})),
               ("POST", r"set-leverage", {"retCode": 110043, "retMsg": "leverage not modified", "result": {}}),
               ("POST", r"order/create", bybit_ok({"orderId": "o1"})),
               ("GET", r"position/list", bybit_ok({"list": [{"size": "0.012", "avgPrice": "60005", "stopLoss": "59000", "side": "Buy"}]}))]
    r = order("bybit").json()
    assert r["ok"] and r["result"]["stop_verified"] and r["result"]["fill_price"] == 60005
    create = [q for q in seen if "order/create" in str(q.url)][0]
    body = json.loads(create.content)
    assert body["stopLoss"] == "59000" and body["qty"] == "0.012" and body["orderType"] == "Market"
    assert body["orderLinkId"] == "mm0123456789abcdef0123456789ab" and len(create.headers["X-BAPI-SIGN"]) == 64


def test_bybit_without_stop_is_closed(ex):
    routes, seen = ex
    routes += [("GET", r"query-api", bybit_ok({"readOnly": 0})),
               ("GET", r"instruments-info", bybit_ok({"list": [{"status": "Trading", "lotSizeFilter": {"qtyStep": "0.001", "minOrderQty": "0.001"},
                                                                "priceFilter": {"tickSize": "0.1"}}]})),
               ("POST", r"set-leverage", bybit_ok({})), ("POST", r"trading-stop", bybit_ok({})),
               ("POST", r"order/create", bybit_ok({"orderId": "o1"})),
               ("GET", r"position/list", bybit_ok({"list": [{"size": "0.012", "avgPrice": "60005", "stopLoss": "", "side": "Buy"}]}))]
    r = order("bybit").json()
    assert r["result"]["closed_for_safety"]
    closes = [json.loads(q.content) for q in seen if "order/create" in str(q.url)]
    assert closes[-1]["reduceOnly"] is True and closes[-1]["side"] == "Sell"
    assert any("trading-stop" in str(q.url) for q in seen)  # it tried to attach the stop first


def okx_ok(d):
    return {"code": "0", "msg": "", "data": d}


def test_okx_open_in_hedge_mode_with_attached_stop(ex):
    routes, seen = ex
    routes += [("GET", r"public/instruments", okx_ok([{"state": "live", "ctVal": "0.01", "lotSz": "0.01", "minSz": "0.01", "tickSz": "0.1"}])),
               ("GET", r"account/config", okx_ok([{"posMode": "long_short_mode"}])),
               ("POST", r"set-leverage", okx_ok([{}])),
               ("POST", r"trade/order", okx_ok([{"ordId": "9", "sCode": "0"}])),
               ("GET", r"trade/order\?", okx_ok([{"accFillSz": "1.23", "avgPx": "60002"}])),
               ("GET", r"account/positions", okx_ok([{"pos": "1.23", "closeOrderAlgo": [{"slTriggerPx": "59000"}]}]))]
    r = order("okx", symbol="BTC-USDT-SWAP").json()
    assert r["ok"] and r["result"]["stop_verified"] and abs(r["result"]["filled_qty"] - 0.0123) < 1e-9
    body = json.loads([q for q in seen if q.method == "POST" and "trade/order" in str(q.url)][0].content)
    assert body["sz"] == "1.23" and body["posSide"] == "long" and body["tdMode"] == "isolated"
    assert body["attachAlgoOrds"][0]["slTriggerPx"] == "59000"
    assert all(q.headers.get("x-simulated-trading") == "1" for q in seen)


def test_close_action(ex):
    routes, seen = ex
    routes += [("GET", r"account/positions", okx_ok([{"pos": "2", "mgnMode": "isolated", "posSide": "net"}])),
               ("POST", r"close-position", okx_ok([{}]))]
    r = order("okx", env="live", action="close", symbol="BTC-USDT-SWAP").json()
    assert r["ok"] and r["result"]["closed_qty"] == 2
