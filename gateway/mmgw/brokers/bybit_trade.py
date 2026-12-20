"""Bybit (V5, Unified account) spot trading for MarketMind (Phase 7): market buy with USDT, a spot TP/SL
stop-loss sell order ('tpslOrder', which holds the coins for the stop), cancel, market sell, read back.
Endpoints: /v5/market/instruments-info, /v5/market/tickers, /v5/order/create, /v5/order/cancel,
/v5/order/realtime, /v5/order/history, /v5/account/wallet-balance. Nothing that moves money out."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from decimal import Decimal
from urllib.parse import urlencode

import httpx

from ..common import TIMEOUT, BrokerError, f, now_ms
from ..trade import base_coin, d, s
from .bybit import HOSTS


class Bybit:
    def __init__(self, http: httpx.Client, creds: dict, environment: str):
        self.http, self.key, self.secret = http, creds["api_key"], creds["api_secret"]
        self.base = HOSTS[environment][0]
        self._rules: dict = {}

    def _call(self, method: str, path: str, params: dict | None = None):
        ts, rw = str(now_ms()), "10000"
        if method == "GET":
            payload = urlencode(params or {})
            url = f"{self.base}{path}" + (f"?{payload}" if payload else "")
            body = None
        else:
            payload = json.dumps(params or {}, separators=(",", ":"))
            url, body = f"{self.base}{path}", payload
        sig = hmac.new(self.secret.encode(), (ts + self.key + rw + payload).encode(), hashlib.sha256).hexdigest()
        headers = {"X-BAPI-API-KEY": self.key, "X-BAPI-SIGN": sig, "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": rw,
                   "content-type": "application/json"}
        r = self.http.request(method, url, headers=headers, content=body)
        try:
            data = r.json()
        except ValueError:
            raise BrokerError("bad_response", f"Bybit returned an unreadable answer (HTTP {r.status_code}).")
        rc = data.get("retCode")
        if rc in (10003, 10004, 10005) or r.status_code == 401:
            raise BrokerError("bad_key", "Bybit did not accept this key for trading (it needs spot trading permission).")
        if rc in (110001, 170213):
            raise BrokerError("not_found", "Order not found.")
        if rc != 0:
            raise BrokerError("broker_error", f"Bybit error {rc}: {str(data.get('retMsg'))[:160]}")
        return data.get("result") or {}

    def rules(self, sym: str) -> dict:
        if sym in self._rules:
            return self._rules[sym]
        lst = self._call("GET", "/v5/market/instruments-info", {"category": "spot", "symbol": sym}).get("list") or []
        if not lst or lst[0].get("status") != "Trading":
            raise BrokerError("bad_symbol", f"{sym} is not trading on Bybit spot.")
        m = lst[0]
        lot, pf = m.get("lotSizeFilter") or {}, m.get("priceFilter") or {}
        r = {"step": lot.get("basePrecision", "0.000001"), "min_qty": lot.get("minOrderQty", "0"),
             "tick": pf.get("tickSize", "0.01"), "min_notional": f(lot.get("minOrderAmt"), 5.0), "stop_market": True}
        self._rules[sym] = r
        return r

    def _order(self, sym: str, order_id: str, tpsl: bool = False) -> dict | None:
        p = {"category": "spot", "symbol": sym, "orderId": order_id}
        if tpsl:
            p["orderFilter"] = "tpslOrder"
        for path in ("/v5/order/realtime", "/v5/order/history"):
            lst = self._call("GET", path, p).get("list") or []
            if lst:
                return lst[0]
        return None

    def _wait_fill(self, sym: str, order_id: str) -> dict:
        o = None
        for _ in range(6):  # a market order fills almost at once; give the history a moment to show it
            o = self._order(sym, order_id)
            if o and o.get("orderStatus") in ("Filled", "PartiallyFilledCanceled", "Cancelled", "Rejected"):
                return o
            time.sleep(0.5)
        return o or {}

    def market_buy_quote(self, sym: str, amount: Decimal, cid: str) -> dict:
        res = self._call("POST", "/v5/order/create", {"category": "spot", "symbol": sym, "side": "Buy", "orderType": "Market",
                                                      "qty": s(amount), "marketUnit": "quoteCoin", "orderLinkId": cid})
        o = self._wait_fill(sym, res.get("orderId"))
        filled = d(o.get("cumExecQty") or 0)
        avg = f(o.get("avgPrice"))
        fee_base = d(o.get("cumExecFee") or 0)  # Bybit takes the spot BUY fee in the coin bought
        return {"order_id": res.get("orderId"), "filled_qty": filled, "avg_price": avg, "fee_base": fee_base,
                "fee_quote": float(fee_base * d(avg)) if avg else 0.0}

    def place_stop(self, sym: str, qty: Decimal, stop: Decimal, r: dict, cid: str) -> str:
        res = self._call("POST", "/v5/order/create", {"category": "spot", "symbol": sym, "side": "Sell", "orderType": "Market",
                                                      "qty": s(qty), "triggerPrice": s(stop), "orderFilter": "tpslOrder",
                                                      "orderLinkId": cid})
        return str(res.get("orderId"))

    def stop_state(self, sym: str, order_id: str) -> tuple[str, float | None, float]:
        o = self._order(sym, order_id, tpsl=True)
        if not o:
            return "missing", None, 0.0
        st = o.get("orderStatus")
        if st in ("Untriggered", "New", "PartiallyFilled", "Triggered"):
            return "open", None, 0.0
        if st == "Filled":
            return "filled", f(o.get("avgPrice")), f(o.get("cumExecFee"), 0.0)
        return "cancelled", None, 0.0

    def cancel_stop(self, sym: str, order_id: str) -> None:
        try:
            self._call("POST", "/v5/order/cancel", {"category": "spot", "symbol": sym, "orderId": order_id, "orderFilter": "tpslOrder"})
        except BrokerError as e:
            if e.code != "not_found":
                raise

    def market_sell(self, sym: str, qty: Decimal, cid: str) -> tuple[Decimal, float | None, float]:
        res = self._call("POST", "/v5/order/create", {"category": "spot", "symbol": sym, "side": "Sell", "orderType": "Market",
                                                      "qty": s(qty), "marketUnit": "baseCoin", "orderLinkId": cid})
        o = self._wait_fill(sym, res.get("orderId"))
        return d(o.get("cumExecQty") or 0), f(o.get("avgPrice")), f(o.get("cumExecFee"), 0.0)

    def price(self, sym: str) -> float | None:
        lst = self._call("GET", "/v5/market/tickers", {"category": "spot", "symbol": sym}).get("list") or []
        return f(lst[0].get("lastPrice")) if lst else None

    def free_base(self, sym: str) -> float:
        base = base_coin(sym)
        lst = self._call("GET", "/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": base}).get("list") or []
        for acct in lst:
            for c in acct.get("coin") or []:
                if c.get("coin") == base:
                    total, locked = f(c.get("walletBalance"), 0.0), f(c.get("locked"), 0.0)
                    return max(0.0, total - locked)
        return 0.0


def adapter(http: httpx.Client, creds: dict, environment: str) -> Bybit:
    return Bybit(http, creds, environment)


def client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT)
