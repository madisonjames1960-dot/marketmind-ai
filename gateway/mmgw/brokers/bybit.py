"""Bybit (V5, Unified account) — read only. Only GET requests."""
import hashlib
import json
import hmac
from urllib.parse import urlencode

import httpx

from ..common import TIMEOUT, BrokerError, empty_result, f, iso_ms, now_ms

HOSTS = {"live": ["https://api.bybit.com"], "demo": ["https://api-demo.bybit.com", "https://api-testnet.bybit.com"]}


class _Client:
    def __init__(self, http: httpx.Client, base: str, key: str, secret: str):
        self.http, self.base, self.key, self.secret = http, base, key, secret

    def post(self, path: str, body: dict, ok_codes: tuple = ()):
        return self.get(path, body, method="POST", ok_codes=ok_codes)

    def get(self, path: str, params: dict | None = None, method: str = "GET", ok_codes: tuple = ()):
        ts, rw = str(now_ms()), "10000"
        h = {"X-BAPI-API-KEY": self.key, "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": rw}
        if method == "POST":
            payload = json.dumps(params or {}, separators=(",", ":"))
            h["X-BAPI-SIGN"] = hmac.new(self.secret.encode(), (ts + self.key + rw + payload).encode(), hashlib.sha256).hexdigest()
            h["Content-Type"] = "application/json"
            r = self.http.post(f"{self.base}{path}", content=payload, headers=h)
        else:
            q = urlencode(params or {})
            h["X-BAPI-SIGN"] = hmac.new(self.secret.encode(), (ts + self.key + rw + q).encode(), hashlib.sha256).hexdigest()
            r = self.http.get(f"{self.base}{path}" + (f"?{q}" if q else ""), headers=h)
        if r.status_code == 403:
            raise BrokerError("region_blocked", "Bybit refused this server's location.")
        try:
            data = r.json()
        except ValueError:
            raise BrokerError("bad_response", f"Bybit returned an unreadable answer (HTTP {r.status_code}).")
        rc = data.get("retCode")
        if rc in (10003, 10004, 33004, 10005) or r.status_code == 401:
            raise BrokerError("bad_key", "Bybit did not accept this key. Check the API key and secret, and that it matches "
                              "the account type you picked (demo or live).")
        if rc != 0 and rc not in ok_codes:
            raise BrokerError("broker_error", f"Bybit error {rc}: {str(data.get('retMsg'))[:160]}", rc)
        return data.get("result") or {}


def read(creds: dict, environment: str, include_trades: bool = True) -> dict:
    out = empty_result("USD")
    with httpx.Client(timeout=TIMEOUT) as http:
        c = None
        last: BrokerError | None = None
        for base in HOSTS[environment]:
            c = _Client(http, base, creds["api_key"], creds["api_secret"])
            try:
                info = c.get("/v5/user/query-api")
                break
            except BrokerError as e:
                last = e
                if e.code != "bad_key":
                    raise
        else:
            raise last  # type: ignore[misc]

        p = info.get("permissions") or {}
        wallet = [x.lower() for x in (p.get("Wallet") or [])]
        trading = any(p.get(k) for k in ("ContractTrade", "Spot", "Options", "Derivatives", "Exchange"))
        out["account_ref"] = info.get("userID")
        out["permissions"] = {"read": True, "read_only_key": info.get("readOnly") == 1,
                              "trade": bool(trading) and info.get("readOnly") != 1,
                              "withdraw": "withdraw" in wallet, "transfer": any("transfer" in w for w in wallet),
                              "ip_restricted": bool(info.get("ips")) and info.get("ips") != ["*"]}
        if environment == "demo":
            out["permissions"]["withdraw"] = False
        if out["permissions"]["withdraw"]:
            return out

        wb = c.get("/v5/account/wallet-balance", {"accountType": "UNIFIED"})
        acct = (wb.get("list") or [{}])[0]
        out["equity"] = f(acct.get("totalEquity"))
        out["available"] = f(acct.get("totalAvailableBalance"))
        out["margin_used"] = f(acct.get("totalInitialMargin"))
        out["unrealized_pl"] = f(acct.get("totalPerpUPL"))
        for coin in acct.get("coin", []):
            qty = f(coin.get("walletBalance"), 0.0)
            if not qty:
                continue
            locked = f(coin.get("locked"), 0.0)
            out["balances"].append({"asset": coin["coin"], "free": qty - locked, "locked": locked,
                                    "value": f(coin.get("usdValue")), "wallet": "unified"})

        for cat, settle in (("linear", "USDT"), ("linear", "USDC"), ("inverse", None)):
            prm = {"category": cat, "limit": 200}
            if settle:
                prm["settleCoin"] = settle
            try:
                for pos in c.get("/v5/position/list", prm).get("list", []):
                    size = f(pos.get("size"), 0.0)
                    if not size:
                        continue
                    out["positions"].append({"symbol": pos["symbol"], "side": "long" if pos.get("side") == "Buy" else "short",
                                             "quantity": size, "entry_price": f(pos.get("avgPrice")), "mark_price": f(pos.get("markPrice")),
                                             "unrealized_pl": f(pos.get("unrealisedPnl")), "leverage": f(pos.get("leverage")),
                                             "stop_loss": f(pos.get("stopLoss")) or None, "take_profit": f(pos.get("takeProfit")) or None,
                                             "wallet": cat})
            except BrokerError as e:
                out["sections_failed"].append(f"{cat} positions: {e.message}")

        for prm in ({"category": "linear", "settleCoin": "USDT"}, {"category": "spot"}):
            try:
                for o in c.get("/v5/order/realtime", {**prm, "limit": 50}).get("list", []):
                    out["open_orders"].append({"id": o["orderId"], "symbol": o["symbol"], "side": o.get("side", "").lower(),
                                               "type": (o.get("stopOrderType") or o.get("orderType") or "").lower(),
                                               "quantity": f(o.get("qty")), "price": f(o.get("price")) or None,
                                               "stop_price": f(o.get("triggerPrice")) or None, "created_at": iso_ms(o.get("createdTime")),
                                               "wallet": prm["category"]})
            except BrokerError as e:
                out["sections_failed"].append(f"{prm['category']} open orders: {e.message}")

        if include_trades:
            for cat in ("linear", "spot"):
                try:
                    for t in c.get("/v5/execution/list", {"category": cat, "limit": 50}).get("list", []):
                        if t.get("execType") not in (None, "Trade"):
                            continue
                        out["trades"].append({"id": f"{cat}-{t['execId']}", "symbol": t["symbol"], "side": t.get("side", "").lower(),
                                              "quantity": f(t.get("execQty"), 0.0), "price": f(t.get("execPrice"), 0.0),
                                              "fee": f(t.get("execFee")), "fee_currency": t.get("feeCurrency"),
                                              "realized_pl": None, "pl_currency": None, "executed_at": iso_ms(t.get("execTime")), "kind": "trade"})
                except BrokerError as e:
                    out["sections_failed"].append(f"{cat} fills: {e.message}")
            try:
                for t in c.get("/v5/position/closed-pnl", {"category": "linear", "limit": 50}).get("list", []):
                    out["trades"].append({"id": f"pnl-{t['orderId']}", "symbol": t["symbol"], "side": "close",
                                          "quantity": f(t.get("closedSize"), 0.0), "price": f(t.get("avgExitPrice"), 0.0),
                                          "fee": None, "fee_currency": None, "realized_pl": f(t.get("closedPnl")), "pl_currency": "USDT",
                                          "executed_at": iso_ms(t.get("updatedTime")), "kind": "trade"})
            except BrokerError as e:
                out["sections_failed"].append(f"closed P/L: {e.message}")
    return out
