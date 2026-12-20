"""Binance spot trading for MarketMind (Phase 7): market buy with USDT, STOP_LOSS sell (or STOP_LOSS_LIMIT
where the market doesn't offer STOP_LOSS), cancel, market sell, and reading those orders back.
Uses only these endpoints: /api/v3/exchangeInfo, /api/v3/order (POST/GET/DELETE), /api/v3/account,
/api/v3/ticker/price. Nothing that moves money out of the account."""
from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal
from urllib.parse import urlencode

import httpx

from ..common import TIMEOUT, BrokerError, f, now_ms
from ..trade import STOP_LIMIT_GAP, base_coin, d, round_to, s
from .binance import HOSTS


class Binance:
    def __init__(self, http: httpx.Client, creds: dict, environment: str):
        self.http, self.key, self.secret = http, creds["api_key"], creds["api_secret"]
        self.base = HOSTS[environment][0][0]
        self._rules: dict = {}

    def _call(self, method: str, path: str, params: dict | None = None, signed: bool = True):
        p = dict(params or {})
        headers = {}
        if signed:
            p.update(timestamp=now_ms(), recvWindow=10000)
            q = urlencode(p)
            q += "&signature=" + hmac.new(self.secret.encode(), q.encode(), hashlib.sha256).hexdigest()
            headers["X-MBX-APIKEY"] = self.key
        else:
            q = urlencode(p)
        r = self.http.request(method, f"{self.base}{path}" + (f"?{q}" if q else ""), headers=headers)
        try:
            data = r.json()
        except ValueError:
            raise BrokerError("bad_response", f"Binance returned an unreadable answer (HTTP {r.status_code}).")
        if r.status_code >= 400:
            code = data.get("code") if isinstance(data, dict) else None
            msg = data.get("msg", "") if isinstance(data, dict) else ""
            if code in (-2014, -2015, -1022):
                raise BrokerError("bad_key", "Binance did not accept this key for trading.")
            if code == -2013:
                raise BrokerError("not_found", "Order not found.")
            raise BrokerError("broker_error", f"Binance error {code}: {msg[:160]}")
        return data

    def rules(self, sym: str) -> dict:
        if sym in self._rules:
            return self._rules[sym]
        info = self._call("GET", "/api/v3/exchangeInfo", {"symbol": sym}, signed=False)
        try:
            m = info["symbols"][0]
        except (KeyError, IndexError):
            raise BrokerError("bad_symbol", f"{sym} is not traded on Binance.")
        if m.get("status") != "TRADING":
            raise BrokerError("bad_symbol", f"{sym} is not trading on Binance right now.")
        flt = {x["filterType"]: x for x in m.get("filters", [])}
        lot, price = flt.get("LOT_SIZE", {}), flt.get("PRICE_FILTER", {})
        notional = flt.get("NOTIONAL") or flt.get("MIN_NOTIONAL") or {}
        r = {"step": lot.get("stepSize", "0.00000001"), "min_qty": lot.get("minQty", "0"), "tick": price.get("tickSize", "0.00000001"),
             "min_notional": f(notional.get("minNotional"), 5.0), "stop_market": "STOP_LOSS" in m.get("orderTypes", [])}
        self._rules[sym] = r
        return r

    def market_buy_quote(self, sym: str, amount: Decimal, cid: str) -> dict:
        o = self._call("POST", "/api/v3/order", {"symbol": sym, "side": "BUY", "type": "MARKET", "quoteOrderQty": s(amount),
                                                 "newClientOrderId": cid, "newOrderRespType": "FULL"})
        filled = d(o.get("executedQty") or 0)
        quote = d(o.get("cummulativeQuoteQty") or 0)
        base = base_coin(sym)
        fee_base = sum((d(x.get("commission") or 0) for x in o.get("fills", []) if x.get("commissionAsset") == base), Decimal(0))
        fee_quote = sum((d(x.get("commission") or 0) for x in o.get("fills", []) if x.get("commissionAsset") == "USDT"), Decimal(0))
        avg = float(quote / filled) if filled else None
        if avg:
            fee_quote += fee_base * d(avg)
        return {"order_id": str(o.get("orderId")), "filled_qty": filled, "avg_price": avg, "fee_base": fee_base, "fee_quote": float(fee_quote)}

    def place_stop(self, sym: str, qty: Decimal, stop: Decimal, r: dict, cid: str) -> str:
        if r["stop_market"]:
            p = {"symbol": sym, "side": "SELL", "type": "STOP_LOSS", "quantity": s(qty), "stopPrice": s(stop), "newClientOrderId": cid}
        else:
            limit = round_to(stop * (1 - STOP_LIMIT_GAP), r["tick"])
            p = {"symbol": sym, "side": "SELL", "type": "STOP_LOSS_LIMIT", "timeInForce": "GTC", "quantity": s(qty),
                 "stopPrice": s(stop), "price": s(limit), "newClientOrderId": cid}
        return str(self._call("POST", "/api/v3/order", p).get("orderId"))

    def stop_state(self, sym: str, order_id: str) -> tuple[str, float | None, float]:
        try:
            o = self._call("GET", "/api/v3/order", {"symbol": sym, "orderId": order_id})
        except BrokerError as e:
            if e.code == "not_found":
                return "missing", None, 0.0
            raise
        st = o.get("status")
        if st in ("NEW", "PARTIALLY_FILLED", "PENDING_NEW"):
            return "open", None, 0.0
        if st == "FILLED":
            qty, quote = d(o.get("executedQty") or 0), d(o.get("cummulativeQuoteQty") or 0)
            return "filled", float(quote / qty) if qty else None, float(quote) * 0.001
        return "cancelled", None, 0.0

    def cancel_stop(self, sym: str, order_id: str) -> None:
        try:
            self._call("DELETE", "/api/v3/order", {"symbol": sym, "orderId": order_id})
        except BrokerError as e:
            if e.code != "not_found":
                raise

    def market_sell(self, sym: str, qty: Decimal, cid: str) -> tuple[Decimal, float | None, float]:
        o = self._call("POST", "/api/v3/order", {"symbol": sym, "side": "SELL", "type": "MARKET", "quantity": s(qty),
                                                 "newClientOrderId": cid, "newOrderRespType": "FULL"})
        sold, quote = d(o.get("executedQty") or 0), d(o.get("cummulativeQuoteQty") or 0)
        fee = sum((d(x.get("commission") or 0) for x in o.get("fills", []) if x.get("commissionAsset") == "USDT"), Decimal(0))
        return sold, (float(quote / sold) if sold else None), float(fee)

    def price(self, sym: str) -> float | None:
        return f(self._call("GET", "/api/v3/ticker/price", {"symbol": sym}, signed=False).get("price"))

    def free_base(self, sym: str) -> float:
        acct = self._call("GET", "/api/v3/account", {"omitZeroBalances": "true"})
        base = base_coin(sym)
        return next((f(b.get("free"), 0.0) for b in acct.get("balances", []) if b.get("asset") == base), 0.0)


def adapter(http: httpx.Client, creds: dict, environment: str) -> Binance:
    return Binance(http, creds, environment)


def client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT)
