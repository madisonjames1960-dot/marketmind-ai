"""Placing and closing MarketMind orders (Phase 7).

Every opening order is a 1× isolated USDT perpetual with its stop-loss held AT THE EXCHANGE.
After the fill we read the stop back. If it can't be confirmed, the position is closed straight away
and the result says so. Nothing here can withdraw or transfer money."""
import time

import httpx

from .brokers import binance as B, bybit as Y, okx as O
from .common import TIMEOUT, BrokerError, f, floor_step, fmt

VERIFY_TRIES = 4
VERIFY_WAIT = 0.6


def _opposite(side: str) -> str:
    return "sell" if side == "buy" else "buy"


# ------------------------------------------------------------------ Binance USD-M futures

def _bn_filters(c, fut, symbol):
    info = c.get(fut, "/fapi/v1/exchangeInfo", {"symbol": symbol}, signed=False)
    sym = next((s for s in info.get("symbols", []) if s["symbol"] == symbol), None)
    if not sym or sym.get("status") != "TRADING":
        raise BrokerError("market_unavailable", f"{symbol} perpetual is not available on Binance.")
    flt = {x["filterType"]: x for x in sym["filters"]}
    lot = flt.get("MARKET_LOT_SIZE") or flt.get("LOT_SIZE") or {}
    return f(lot.get("stepSize"), 0.001), f(lot.get("minQty"), 0.0), f((flt.get("MIN_NOTIONAL") or {}).get("notional"), 0.0), \
        f((flt.get("PRICE_FILTER") or {}).get("tickSize"), 0.01)


def _round_price(p: float, tick: float) -> str:
    return fmt(round(round(p / tick) * tick, 10)) if tick else fmt(p)


def _bn_stop_orders(c, fut, symbol) -> list[dict]:
    found = []
    try:
        for o in c.get(fut, "/fapi/v1/openAlgoOrders", {"symbol": symbol}):
            found.append({"type": o.get("orderType") or o.get("type"), "price": f(o.get("triggerPrice")), "id": o.get("algoId")})
    except BrokerError:
        pass
    try:
        for o in c.get(fut, "/fapi/v1/openOrders", {"symbol": symbol}):
            found.append({"type": o.get("type"), "price": f(o.get("stopPrice")), "id": o.get("orderId")})
    except BrokerError:
        pass
    return found


def _bn_conditional(c, fut, symbol, side, typ, trigger, cid):
    """Binance moved stop orders to its 'algo' service in late 2025; try that first, then the classic way."""
    try:
        return c.post(fut, "/fapi/v1/algoOrder", {"algoType": "CONDITIONAL", "symbol": symbol, "side": side.upper(), "type": typ,
                                                  "triggerPrice": trigger, "closePosition": "true", "workingType": "MARK_PRICE",
                                                  "clientAlgoId": cid})
    except BrokerError:
        return c.post(fut, "/fapi/v1/order", {"symbol": symbol, "side": side.upper(), "type": typ, "stopPrice": trigger,
                                              "closePosition": "true", "workingType": "MARK_PRICE", "newClientOrderId": cid})


def _bn_position(c, fut, symbol) -> float:
    for p in c.get(fut, "/fapi/v3/positionRisk", {"symbol": symbol}):
        return f(p.get("positionAmt"), 0.0)
    return 0.0


def binance_open(c, fut, o: dict) -> dict:
    sym, side = o["symbol"], o["side"]
    step, min_qty, min_notional, tick = _bn_filters(c, fut, sym)
    qty = floor_step(o["quantity"], step)
    if qty < min_qty or qty * o["ref_price"] < min_notional:
        raise BrokerError("too_small", f"Size {qty} is below Binance's minimum for {sym}. Raise the risk or pick another market.")
    try:
        c.post(fut, "/fapi/v1/marginType", {"symbol": sym, "marginType": "ISOLATED"})
    except BrokerError as e:
        if e.broker_code != -4046:  # "no need to change"
            raise
    c.post(fut, "/fapi/v1/leverage", {"symbol": sym, "leverage": 1})
    r = c.post(fut, "/fapi/v1/order", {"symbol": sym, "side": side.upper(), "type": "MARKET", "quantity": fmt(qty),
                                       "newClientOrderId": o["client_order_id"], "newOrderRespType": "RESULT"})
    filled = f(r.get("executedQty"), 0.0)
    price = f(r.get("avgPrice"), o["ref_price"]) or o["ref_price"]
    out = {"filled_qty": filled, "fill_price": price, "broker_order_id": str(r.get("orderId")), "stop_verified": False}
    if filled <= 0:
        raise BrokerError("not_filled", "Binance did not fill the order.")
    close_side = _opposite(side)
    errors = []
    for typ, trig, suffix in (("STOP_MARKET", o["stop_loss"], "s"), ("TAKE_PROFIT_MARKET", o["take_profit"], "t")):
        try:
            _bn_conditional(c, fut, sym, close_side, typ, _round_price(trig, tick), o["client_order_id"] + suffix)
        except BrokerError as e:
            errors.append(f"{typ}: {e.message}")
    for _ in range(VERIFY_TRIES):
        stops = [s for s in _bn_stop_orders(c, fut, sym) if s["type"] == "STOP_MARKET"]
        if stops:
            out["stop_verified"], out["stop_price"] = True, stops[0]["price"]
            break
        time.sleep(VERIFY_WAIT)
    if not out["stop_verified"]:
        _bn_close(c, fut, sym)
        out.update(closed_for_safety=True, errors=errors)
    return out


def _bn_close(c, fut, sym) -> dict:
    amt = _bn_position(c, fut, sym)
    res = {"closed_qty": 0.0}
    if amt:
        r = c.post(fut, "/fapi/v1/order", {"symbol": sym, "side": "SELL" if amt > 0 else "BUY", "type": "MARKET",
                                           "quantity": fmt(abs(amt)), "reduceOnly": "true", "newOrderRespType": "RESULT"})
        res = {"closed_qty": abs(amt), "exit_price": f(r.get("avgPrice")), "broker_order_id": str(r.get("orderId"))}
    for path in ("/fapi/v1/algoOpenOrders", "/fapi/v1/allOpenOrders"):
        try:
            c.delete(fut, path, {"symbol": sym})
        except BrokerError:
            pass
    return res


# ------------------------------------------------------------------ Bybit linear

def bybit_open(c, o: dict) -> dict:
    sym, side = o["symbol"], o["side"]
    info = c.get("/v5/market/instruments-info", {"category": "linear", "symbol": sym}).get("list") or []
    if not info or info[0].get("status") != "Trading":
        raise BrokerError("market_unavailable", f"{sym} perpetual is not available on Bybit.")
    lot = info[0]["lotSizeFilter"]
    tick = f(info[0]["priceFilter"]["tickSize"], 0.01)
    qty = floor_step(o["quantity"], f(lot.get("qtyStep"), 0.001))
    if qty < f(lot.get("minOrderQty"), 0.0) or qty * o["ref_price"] < f(lot.get("minNotionalValue"), 0.0):
        raise BrokerError("too_small", f"Size {qty} is below Bybit's minimum for {sym}. Raise the risk or pick another market.")
    c.post("/v5/position/set-leverage", {"category": "linear", "symbol": sym, "buyLeverage": "1", "sellLeverage": "1"},
           ok_codes=(110043,))
    r = c.post("/v5/order/create", {"category": "linear", "symbol": sym, "side": "Buy" if side == "buy" else "Sell",
                                    "orderType": "Market", "qty": fmt(qty), "positionIdx": 0, "orderLinkId": o["client_order_id"],
                                    "stopLoss": _round_price(o["stop_loss"], tick), "takeProfit": _round_price(o["take_profit"], tick),
                                    "tpslMode": "Full", "slTriggerBy": "MarkPrice", "tpTriggerBy": "MarkPrice"})
    out = {"broker_order_id": r.get("orderId"), "stop_verified": False, "filled_qty": 0.0, "fill_price": o["ref_price"]}
    for i in range(VERIFY_TRIES):
        pos = [p for p in c.get("/v5/position/list", {"category": "linear", "symbol": sym}).get("list", []) if f(p.get("size"), 0)]
        if pos:
            out["filled_qty"], out["fill_price"] = f(pos[0]["size"]), f(pos[0].get("avgPrice"), o["ref_price"])
            if f(pos[0].get("stopLoss")):
                out["stop_verified"], out["stop_price"] = True, f(pos[0]["stopLoss"])
                break
            if i == 1:  # attach the stop to the position as a second try
                try:
                    c.post("/v5/position/trading-stop", {"category": "linear", "symbol": sym, "positionIdx": 0, "tpslMode": "Full",
                                                         "stopLoss": _round_price(o["stop_loss"], tick), "slTriggerBy": "MarkPrice"})
                except BrokerError:
                    pass
        time.sleep(VERIFY_WAIT)
    if out["filled_qty"] <= 0:
        raise BrokerError("not_filled", "Bybit did not fill the order.")
    if not out["stop_verified"]:
        bybit_close(c, sym)
        out["closed_for_safety"] = True
    return out


def bybit_close(c, sym: str) -> dict:
    res = {"closed_qty": 0.0}
    for p in c.get("/v5/position/list", {"category": "linear", "symbol": sym}).get("list", []):
        size = f(p.get("size"), 0.0)
        if size:
            r = c.post("/v5/order/create", {"category": "linear", "symbol": sym, "side": "Sell" if p["side"] == "Buy" else "Buy",
                                            "orderType": "Market", "qty": fmt(size), "reduceOnly": True, "positionIdx": 0})
            res = {"closed_qty": size, "broker_order_id": r.get("orderId")}
    return res


# ------------------------------------------------------------------ OKX swaps

def okx_open(c, o: dict) -> dict:
    inst, side = o["symbol"], o["side"]
    info = c.get("/api/v5/public/instruments", {"instType": "SWAP", "instId": inst})
    if not info or info[0].get("state") != "live":
        raise BrokerError("market_unavailable", f"{inst} is not available on OKX.")
    ct_val, lot, min_sz, tick = f(info[0]["ctVal"], 1.0), f(info[0]["lotSz"], 1.0), f(info[0]["minSz"], 1.0), f(info[0]["tickSz"], 0.01)
    contracts = floor_step(o["quantity"] / ct_val, lot)
    if contracts < min_sz:
        raise BrokerError("too_small", f"Size is below OKX's minimum of {min_sz} contract(s) for {inst}. Raise the risk or pick another market.")
    cfg = (c.get("/api/v5/account/config") or [{}])[0]
    hedge = cfg.get("posMode") == "long_short_mode"
    pos_side = ("long" if side == "buy" else "short") if hedge else None
    lev = {"instId": inst, "lever": "1", "mgnMode": "isolated"}
    if hedge:
        lev["posSide"] = pos_side
    c.post("/api/v5/account/set-leverage", lev)
    body = {"instId": inst, "tdMode": "isolated", "side": side, "ordType": "market", "sz": fmt(contracts),
            "clOrdId": o["client_order_id"],
            "attachAlgoOrds": [{"attachAlgoClOrdId": o["client_order_id"] + "a",
                                "slTriggerPx": _round_price(o["stop_loss"], tick), "slOrdPx": "-1", "slTriggerPxType": "mark",
                                "tpTriggerPx": _round_price(o["take_profit"], tick), "tpOrdPx": "-1", "tpTriggerPxType": "mark"}]}
    if hedge:
        body["posSide"] = pos_side
    r = (c.post("/api/v5/trade/order", body) or [{}])[0]
    out = {"broker_order_id": r.get("ordId"), "stop_verified": False, "filled_qty": 0.0, "fill_price": o["ref_price"]}
    for _ in range(VERIFY_TRIES):
        od = (c.get("/api/v5/trade/order", {"instId": inst, "clOrdId": o["client_order_id"]}) or [{}])[0]
        out["filled_qty"] = f(od.get("accFillSz"), 0.0) * ct_val
        out["fill_price"] = f(od.get("avgPx"), o["ref_price"]) or o["ref_price"]
        stops = []
        for p in c.get("/api/v5/account/positions", {"instId": inst}):
            stops += [f(a.get("slTriggerPx")) for a in (p.get("closeOrderAlgo") or []) if f(a.get("slTriggerPx"))]
        if not stops:
            for a in c.get("/api/v5/trade/orders-algo-pending", {"ordType": "oco", "instId": inst}) + \
                     c.get("/api/v5/trade/orders-algo-pending", {"ordType": "conditional", "instId": inst}):
                if f(a.get("slTriggerPx")):
                    stops.append(f(a.get("slTriggerPx")))
        if out["filled_qty"] and stops:
            out["stop_verified"], out["stop_price"] = True, stops[0]
            break
        time.sleep(VERIFY_WAIT)
    if out["filled_qty"] <= 0:
        raise BrokerError("not_filled", "OKX did not fill the order.")
    if not out["stop_verified"]:
        okx_close(c, inst)
        out["closed_for_safety"] = True
    return out


def okx_close(c, inst: str) -> dict:
    res = {"closed_qty": 0.0}
    for p in c.get("/api/v5/account/positions", {"instId": inst}):
        if f(p.get("pos"), 0.0):
            body = {"instId": inst, "mgnMode": p.get("mgnMode") or "isolated", "autoCxl": True}
            if p.get("posSide") in ("long", "short"):
                body["posSide"] = p["posSide"]
            c.post("/api/v5/trade/close-position", body)
            res = {"closed_qty": abs(f(p.get("pos"), 0.0))}
    return res


# ------------------------------------------------------------------ entry point

def run(provider: str, environment: str, creds: dict, order: dict) -> dict:
    """order: {action: open|close, symbol, side, quantity, ref_price, stop_loss, take_profit, client_order_id}"""
    with httpx.Client(timeout=TIMEOUT) as http:
        if provider == "binance":
            c = B._Client(http, creds["api_key"], creds["api_secret"])
            last = None
            for spot, fut in B.HOSTS[environment]:
                try:
                    c.get(fut, "/fapi/v3/balance")  # find the host that accepts this key
                    break
                except BrokerError as e:
                    last = e
                    if e.code != "bad_key":
                        raise
            else:
                raise last  # type: ignore[misc]
            return binance_open(c, fut, order) if order["action"] == "open" else _bn_close(c, fut, order["symbol"])
        if provider == "bybit":
            last = None
            for base in Y.HOSTS[environment]:
                c = Y._Client(http, base, creds["api_key"], creds["api_secret"])
                try:
                    c.get("/v5/user/query-api")
                    break
                except BrokerError as e:
                    last = e
                    if e.code != "bad_key":
                        raise
            else:
                raise last  # type: ignore[misc]
            return bybit_open(c, order) if order["action"] == "open" else bybit_close(c, order["symbol"])
        if provider == "okx":
            if not creds.get("passphrase"):
                raise BrokerError("bad_key", "OKX keys need the passphrase.")
            c = O._Client(http, creds["api_key"], creds["api_secret"], creds["passphrase"], environment == "demo")
            return okx_open(c, order) if order["action"] == "open" else okx_close(c, order["symbol"])
    raise BrokerError("bad_request", "Unknown exchange.")
