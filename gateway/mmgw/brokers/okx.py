"""OKX (V5) — read only. Only GET requests. Demo uses the 'x-simulated-trading: 1' header."""
import base64
import hashlib
import json
import hmac
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx

from ..common import TIMEOUT, BrokerError, empty_result, f, iso_ms

BASE = "https://www.okx.com"


class _Client:
    def __init__(self, http, key, secret, passphrase, demo):
        self.http, self.key, self.secret, self.passphrase, self.demo = http, key, secret, passphrase, demo

    def post(self, path: str, body: dict | list):
        return self.get(path, body, method="POST")

    def get(self, path: str, params=None, method: str = "GET"):
        now = datetime.now(timezone.utc)
        ts = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
        if method == "POST":
            rp, payload = path, json.dumps(params, separators=(",", ":"))
        else:
            rp, payload = path + (f"?{urlencode(params)}" if params else ""), ""
        sig = base64.b64encode(hmac.new(self.secret.encode(), (ts + method + rp + payload).encode(), hashlib.sha256).digest()).decode()
        h = {"OK-ACCESS-KEY": self.key, "OK-ACCESS-SIGN": sig, "OK-ACCESS-TIMESTAMP": ts, "OK-ACCESS-PASSPHRASE": self.passphrase}
        if self.demo:
            h["x-simulated-trading"] = "1"
        if method == "POST":
            h["Content-Type"] = "application/json"
            r = self.http.post(BASE + rp, content=payload, headers=h)
        else:
            r = self.http.get(BASE + rp, headers=h)
        try:
            data = r.json()
        except ValueError:
            raise BrokerError("bad_response", f"OKX returned an unreadable answer (HTTP {r.status_code}).")
        code = str(data.get("code"))
        if code in ("50111", "50113", "50105", "50101", "50119", "50100"):
            hint = " It looks like a demo key used as live, or the other way round." if code == "50101" else ""
            raise BrokerError("bad_key", "OKX did not accept this key. Check the API key, secret and passphrase." + hint)
        if code != "0":
            detail = ""
            for d in data.get("data") or []:
                if isinstance(d, dict) and d.get("sMsg"):
                    detail = " — " + str(d["sMsg"])[:120]
            raise BrokerError("broker_error", f"OKX error {code}: {str(data.get('msg'))[:120]}{detail}", code)
        return data.get("data") or []


def read(creds: dict, environment: str, include_trades: bool = True) -> dict:
    out = empty_result("USD")
    if not creds.get("passphrase"):
        raise BrokerError("bad_key", "OKX keys need the passphrase you set when creating the key.")
    with httpx.Client(timeout=TIMEOUT) as http:
        c = _Client(http, creds["api_key"], creds["api_secret"], creds["passphrase"], environment == "demo")
        cfg = (c.get("/api/v5/account/config") or [{}])[0]
        perm = [x.strip() for x in str(cfg.get("perm", "")).split(",") if x.strip()]
        out["account_ref"] = cfg.get("uid") or cfg.get("mainUid")
        out["permissions"] = {"read": True, "trade": "trade" in perm, "withdraw": "withdraw" in perm and environment == "live",
                              "read_only_key": perm == ["read_only"], "ip_restricted": bool(cfg.get("ip"))}
        if out["permissions"]["withdraw"]:
            return out

        bal = (c.get("/api/v5/account/balance") or [{}])[0]
        out["equity"] = f(bal.get("totalEq"))
        out["margin_used"] = f(bal.get("imr"))
        out["unrealized_pl"] = f(bal.get("upl"))
        avail = 0.0
        for d in bal.get("details", []):
            eq = f(d.get("eq"), 0.0)
            if not eq:
                continue
            free = f(d.get("availBal"), eq)
            if d.get("ccy") in ("USDT", "USDC", "USD"):
                avail += f(d.get("availEq"), free) or 0.0
            out["balances"].append({"asset": d["ccy"], "free": free, "locked": f(d.get("frozenBal"), 0.0),
                                    "value": f(d.get("eqUsd")), "wallet": "trading"})
        out["available"] = round(avail, 2)

        try:
            for p in c.get("/api/v5/account/positions"):
                qty = f(p.get("pos"), 0.0)
                if not qty:
                    continue
                side = p.get("posSide")
                if side not in ("long", "short"):
                    side = "long" if qty > 0 else "short"
                sl = tp = None
                for a in p.get("closeOrderAlgo") or []:
                    sl = sl or f(a.get("slTriggerPx")) or None
                    tp = tp or f(a.get("tpTriggerPx")) or None
                out["positions"].append({"symbol": p["instId"], "side": side, "quantity": abs(qty), "entry_price": f(p.get("avgPx")),
                                         "mark_price": f(p.get("markPx")), "unrealized_pl": f(p.get("upl")), "leverage": f(p.get("lever")),
                                         "stop_loss": sl, "take_profit": tp, "wallet": p.get("instType", "").lower()})
        except BrokerError as e:
            out["sections_failed"].append(f"positions: {e.message}")
        # Stop-loss orders placed separately (not attached to the position)
        try:
            for a in c.get("/api/v5/trade/orders-algo-pending", {"ordType": "conditional"}) + \
                     c.get("/api/v5/trade/orders-algo-pending", {"ordType": "oco"}):
                for pos in out["positions"]:
                    if pos["symbol"] == a.get("instId"):
                        pos["stop_loss"] = pos["stop_loss"] or f(a.get("slTriggerPx")) or None
                        pos["take_profit"] = pos["take_profit"] or f(a.get("tpTriggerPx")) or None
        except BrokerError as e:
            out["sections_failed"].append(f"stop orders: {e.message}")
        try:
            for o in c.get("/api/v5/trade/orders-pending"):
                out["open_orders"].append({"id": o["ordId"], "symbol": o["instId"], "side": o.get("side", ""),
                                           "type": o.get("ordType", ""), "quantity": f(o.get("sz")), "price": f(o.get("px")) or None,
                                           "stop_price": None, "created_at": iso_ms(o.get("cTime")), "wallet": o.get("instType", "").lower()})
        except BrokerError as e:
            out["sections_failed"].append(f"open orders: {e.message}")
        if include_trades:
            try:
                for t in c.get("/api/v5/trade/fills", {"limit": 100}):
                    fee = f(t.get("fee"))
                    out["trades"].append({"id": f"fill-{t.get('instId')}-{t['tradeId']}", "symbol": t["instId"], "side": t.get("side", ""),
                                          "quantity": f(t.get("fillSz"), 0.0), "price": f(t.get("fillPx"), 0.0),
                                          "fee": -fee if fee is not None else None, "fee_currency": t.get("feeCcy"),
                                          "realized_pl": f(t.get("fillPnl")) or None, "pl_currency": t.get("feeCcy") if f(t.get("fillPnl")) else None,
                                          "executed_at": iso_ms(t.get("ts")), "kind": "trade"})
            except BrokerError as e:
                out["sections_failed"].append(f"fills: {e.message}")
    return out
