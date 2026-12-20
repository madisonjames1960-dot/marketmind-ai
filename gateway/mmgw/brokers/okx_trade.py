"""OKX (V5) spot trading for MarketMind (Phase 7), cash mode only (no borrowing): market buy with USDT,
a 'conditional' stop-loss sell algo order, cancel, market sell, read back. Demo uses the
'x-simulated-trading: 1' header. Endpoints: /api/v5/public/instruments, /api/v5/market/ticker,
/api/v5/trade/order (POST/GET), /api/v5/trade/order-algo (POST/GET), /api/v5/trade/cancel-algos,
/api/v5/account/balance. Nothing that moves money out."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlencode

import httpx

from ..common import TIMEOUT, BrokerError, f
from ..trade import base_coin, d, s

BASE = "https://www.okx.com"


class OKX:
    def __init__(self, http: httpx.Client, creds: dict, environment: str):
        if not creds.get("passphrase"):
            raise BrokerError("bad_key", "OKX keys need the passphrase.")
        self.http, self.key, self.secret, self.passphrase = http, creds["api_key"], creds["api_secret"], creds["passphrase"]
        self.demo = environment == "demo"
        self._rules: dict = {}

    def _call(self, method: str, path: str, params: dict | list | None = None):
        if method == "GET":
            rp = path + (f"?{urlencode(params)}" if params else "")
            body = ""
        else:
            rp, body = path, json.dumps(params or {}, separators=(",", ":"))
        now = datetime.now(timezone.utc)
        ts = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
        sig = base64.b64encode(hmac.new(self.secret.encode(), (ts + method + rp + body).encode(), hashlib.sha256).digest()).decode()
        h = {"OK-ACCESS-KEY": self.key, "OK-ACCESS-SIGN": sig, "OK-ACCESS-TIMESTAMP": ts, "OK-ACCESS-PASSPHRASE": self.passphrase,
             "content-type": "application/json"}
        if self.demo:
            h["x-simulated-trading"] = "1"
        r = self.http.request(method, BASE + rp, headers=h, content=body or None)
        try:
            data = r.json()
        except ValueError:
            raise BrokerError("bad_response", f"OKX returned an unreadable answer (HTTP {r.status_code}).")
        code = str(data.get("code"))
        if code in ("50111", "50113", "50105", "50101", "50119", "50100"):
            raise BrokerError("bad_key", "OKX did not accept this key for trading (it needs Trade permission).")
        if code in ("51603", "51603"):
            raise BrokerError("not_found", "Order not found.")
        if code != "0":
            first = (data.get("data") or [{}])[0] if isinstance(data.get("data"), list) else {}
            raise BrokerError("broker_error", f"OKX error {code}: {str(first.get('sMsg') or data.get('msg'))[:160]}")
        return data.get("data") or []

    def rules(self, sym: str) -> dict:
        if sym in self._rules:
            return self._rules[sym]
        lst = self._call("GET", "/api/v5/public/instruments", {"instType": "SPOT", "instId": sym})
        if not lst or lst[0].get("state") != "live":
            raise BrokerError("bad_symbol", f"{sym} is not trading on OKX spot.")
        m = lst[0]
        r = {"step": m.get("lotSz", "0.00000001"), "min_qty": m.get("minSz", "0"), "tick": m.get("tickSz", "0.01"),
             "min_notional": 5.0, "stop_market": True}
        self._rules[sym] = r
        return r

    def _wait_fill(self, sym: str, ord_id: str) -> dict:
        o = {}
        for _ in range(6):
            lst = self._call("GET", "/api/v5/trade/order", {"instId": sym, "ordId": ord_id})
            o = lst[0] if lst else {}
            if o.get("state") in ("filled", "canceled", "mmp_canceled"):
                return o
            time.sleep(0.5)
        return o

    def market_buy_quote(self, sym: str, amount: Decimal, cid: str) -> dict:
        res = self._call("POST", "/api/v5/trade/order", {"instId": sym, "tdMode": "cash", "side": "buy", "ordType": "market",
                                                         "sz": s(amount), "tgtCcy": "quote_ccy", "clOrdId": cid})
        ord_id = res[0].get("ordId") if res else None
        o = self._wait_fill(sym, ord_id)
        filled, avg = d(o.get("accFillSz") or 0), f(o.get("avgPx"))
        fee = abs(d(o.get("fee") or 0))  # OKX gives fees as negative numbers
        fee_base = fee if o.get("feeCcy") == base_coin(sym) else Decimal(0)
        fee_quote = fee if o.get("feeCcy") == "USDT" else (fee * d(avg) if avg else Decimal(0))
        return {"order_id": ord_id, "filled_qty": filled, "avg_price": avg, "fee_base": fee_base, "fee_quote": float(fee_quote)}

    def place_stop(self, sym: str, qty: Decimal, stop: Decimal, r: dict, cid: str) -> str:
        res = self._call("POST", "/api/v5/trade/order-algo", {"instId": sym, "tdMode": "cash", "side": "sell", "ordType": "conditional",
                                                              "sz": s(qty), "slTriggerPx": s(stop), "slOrdPx": "-1", "algoClOrdId": cid})
        return str(res[0].get("algoId")) if res else ""

    def stop_state(self, sym: str, algo_id: str) -> tuple[str, float | None, float]:
        lst = self._call("GET", "/api/v5/trade/order-algo", {"algoId": algo_id})
        if not lst:
            return "missing", None, 0.0
        a = lst[0]
        st = a.get("state")
        if st == "live":
            return "open", None, 0.0
        if st == "effective":
            ord_id = a.get("ordId") or (a.get("ordIdList") or [None])[0]
            if ord_id:
                o = self._wait_fill(sym, ord_id)
                fee = abs(f(o.get("fee"), 0.0))
                return "filled", f(o.get("avgPx")), fee
            return "filled", f(a.get("slTriggerPx")), 0.0
        return "cancelled", None, 0.0

    def cancel_stop(self, sym: str, algo_id: str) -> None:
        try:
            self._call("POST", "/api/v5/trade/cancel-algos", [{"algoId": algo_id, "instId": sym}])
        except BrokerError as e:
            if e.code != "not_found":
                raise

    def market_sell(self, sym: str, qty: Decimal, cid: str) -> tuple[Decimal, float | None, float]:
        res = self._call("POST", "/api/v5/trade/order", {"instId": sym, "tdMode": "cash", "side": "sell", "ordType": "market",
                                                         "sz": s(qty), "clOrdId": cid})
        o = self._wait_fill(sym, res[0].get("ordId") if res else "")
        return d(o.get("accFillSz") or 0), f(o.get("avgPx")), abs(f(o.get("fee"), 0.0))

    def price(self, sym: str) -> float | None:
        lst = self._call("GET", "/api/v5/market/ticker", {"instId": sym})
        return f(lst[0].get("last")) if lst else None

    def free_base(self, sym: str) -> float:
        lst = self._call("GET", "/api/v5/account/balance", {"ccy": base_coin(sym)})
        for acct in lst:
            for c in acct.get("details") or []:
                if c.get("ccy") == base_coin(sym):
                    return f(c.get("availBal"), 0.0)
        return 0.0


def adapter(http: httpx.Client, creds: dict, environment: str) -> OKX:
    return OKX(http, creds, environment)


def client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT)
