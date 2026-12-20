"""Binance — read only: spot balances, USD-M futures, open orders, recent fills and realised P/L.
Only GET requests. No order, transfer or withdrawal endpoint exists in this file."""
import hashlib
import hmac
from urllib.parse import urlencode

import httpx

from ..common import STABLES, TIMEOUT, BrokerError, empty_result, f, iso_ms, now_ms

HOSTS = {
    "live": [("https://api.binance.com", "https://fapi.binance.com")],
    # Binance "Demo Trading" keys first, then the older spot/futures testnet keys.
    "demo": [("https://demo-api.binance.com", "https://demo-fapi.binance.com"),
             ("https://testnet.binance.vision", "https://testnet.binancefuture.com")],
}


class _Client:
    def __init__(self, http: httpx.Client, key: str, secret: str):
        self.http, self.key, self.secret = http, key, secret

    def post(self, base: str, path: str, params: dict) -> dict:
        return self.get(base, path, params, method="POST")

    def delete(self, base: str, path: str, params: dict) -> dict:
        return self.get(base, path, params, method="DELETE")

    def get(self, base: str, path: str, params: dict | None = None, signed: bool = True, method: str = "GET"):
        p = dict(params or {})
        headers = {}
        if signed:
            p.update(timestamp=now_ms(), recvWindow=10000)
            q = urlencode(p)
            p_sig = hmac.new(self.secret.encode(), q.encode(), hashlib.sha256).hexdigest()
            url = f"{base}{path}?{q}&signature={p_sig}"
            headers["X-MBX-APIKEY"] = self.key
        else:
            url = f"{base}{path}" + (f"?{urlencode(p)}" if p else "")
        r = self.http.request(method, url, headers=headers)
        if r.status_code == 451 or r.status_code == 403 and "cloudfront" in r.text.lower():
            raise BrokerError("region_blocked", "Binance refused this server's location.")
        try:
            data = r.json()
        except ValueError:
            raise BrokerError("bad_response", f"Binance returned an unreadable answer (HTTP {r.status_code}).")
        if r.status_code >= 400:
            code = data.get("code") if isinstance(data, dict) else None
            msg = data.get("msg", "") if isinstance(data, dict) else ""
            if code in (-2014, -2015, -1022, -2008):
                raise BrokerError("bad_key", "Binance did not accept this key. Check you copied the API key and secret "
                                  "correctly, and that it is a " + ("Demo Trading" if "demo" in base or "testnet" in base else "live") + " key.")
            raise BrokerError("broker_error", f"Binance error {code}: {msg[:160]}", code)
        return data


def read(creds: dict, environment: str, include_trades: bool = True) -> dict:
    out = empty_result("USDT")
    last_err: BrokerError | None = None
    with httpx.Client(timeout=TIMEOUT) as http:
        c = _Client(http, creds["api_key"], creds["api_secret"])
        for spot, fut in HOSTS[environment]:
            try:
                acct = c.get(spot, "/api/v3/account", {"omitZeroBalances": "true"})
                break
            except BrokerError as e:
                last_err = e
                if e.code != "bad_key":
                    raise
        else:
            raise last_err  # type: ignore[misc]

        out["account_ref"] = acct.get("uid")
        perms = {"read": True, "trade": bool(acct.get("canTrade")), "withdraw": None, "futures": None, "ip_restricted": None}
        if environment == "live":
            try:
                rs = c.get(spot, "/sapi/v1/account/apiRestrictions")
                perms.update(trade=bool(rs.get("enableSpotAndMarginTrading")), withdraw=bool(rs.get("enableWithdrawals")),
                             futures=bool(rs.get("enableFutures")), ip_restricted=bool(rs.get("ipRestrict")),
                             transfer=bool(rs.get("enableInternalTransfer") or rs.get("permitsUniversalTransfer")))
            except BrokerError as e:
                out["sections_failed"].append(f"key permissions: {e.message}")
        else:
            perms["withdraw"] = False  # demo money cannot be withdrawn
        out["permissions"] = perms
        if perms.get("withdraw"):
            return out  # caller rejects the key; no account data is read

        # Spot balances, valued in USDT
        prices: dict[str, float] = {}
        try:
            for t in c.get(spot, "/api/v3/ticker/price", signed=False):
                prices[t["symbol"]] = f(t["price"], 0.0)
        except BrokerError as e:
            out["sections_failed"].append(f"prices: {e.message}")
        spot_value = 0.0
        unpriced = []
        for b in acct.get("balances", []):
            free, locked = f(b.get("free"), 0.0), f(b.get("locked"), 0.0)
            qty = free + locked
            if qty <= 0:
                continue
            a = b["asset"]
            px = 1.0 if a in STABLES else prices.get(a + "USDT")
            value = qty * px if px else None
            if value is None:
                unpriced.append(a)
            else:
                spot_value += value
            out["balances"].append({"asset": a, "free": free, "locked": locked, "value": value, "wallet": "spot"})
        if unpriced:
            out["sections_failed"].append("no USDT price for: " + ", ".join(unpriced[:10]))

        try:
            for o in c.get(spot, "/api/v3/openOrders"):
                out["open_orders"].append({"id": str(o["orderId"]), "symbol": o["symbol"], "side": o["side"].lower(),
                                           "type": o["type"].lower(), "quantity": f(o.get("origQty")), "price": f(o.get("price")) or None,
                                           "stop_price": f(o.get("stopPrice")) or None, "created_at": iso_ms(o.get("time")), "wallet": "spot"})
        except BrokerError as e:
            out["sections_failed"].append(f"spot open orders: {e.message}")

        # USD-M futures (skipped quietly if the account has none)
        fut_equity = fut_avail = fut_margin = fut_upl = 0.0
        try:
            fa = c.get(fut, "/fapi/v3/account")
            fut_equity = f(fa.get("totalMarginBalance"), 0.0)
            fut_avail = f(fa.get("availableBalance"), 0.0)
            fut_margin = f(fa.get("totalInitialMargin"), 0.0)
            fut_upl = f(fa.get("totalUnrealizedProfit"), 0.0)
            if fut_equity:
                out["balances"].append({"asset": "USDT", "free": fut_avail, "locked": fut_margin, "value": fut_equity, "wallet": "futures"})
            stops: dict[str, float] = {}
            takes: dict[str, float] = {}
            for o in c.get(fut, "/fapi/v1/openOrders"):
                typ = o.get("type", "")
                if typ in ("STOP_MARKET", "STOP") and (o.get("closePosition") or o.get("reduceOnly")):
                    stops[o["symbol"]] = f(o.get("stopPrice"))
                elif typ in ("TAKE_PROFIT_MARKET", "TAKE_PROFIT") and (o.get("closePosition") or o.get("reduceOnly")):
                    takes[o["symbol"]] = f(o.get("stopPrice"))
                out["open_orders"].append({"id": str(o["orderId"]), "symbol": o["symbol"], "side": o["side"].lower(),
                                           "type": typ.lower(), "quantity": f(o.get("origQty")), "price": f(o.get("price")) or None,
                                           "stop_price": f(o.get("stopPrice")) or None, "created_at": iso_ms(o.get("time")), "wallet": "futures"})
            try:  # stop orders placed through Binance's newer "algo" service
                for o in c.get(fut, "/fapi/v1/openAlgoOrders"):
                    typ = o.get("orderType") or o.get("type") or ""
                    if typ in ("STOP_MARKET", "STOP"):
                        stops[o["symbol"]] = f(o.get("triggerPrice"))
                    elif typ in ("TAKE_PROFIT_MARKET", "TAKE_PROFIT"):
                        takes[o["symbol"]] = f(o.get("triggerPrice"))
            except BrokerError:
                pass
            for p in fa.get("positions", []):
                amt = f(p.get("positionAmt"), 0.0)
                if not amt:
                    continue
                sym = p["symbol"]
                notional = f(p.get("notional"), 0.0)
                out["positions"].append({"symbol": sym, "side": "long" if amt > 0 else "short", "quantity": abs(amt),
                                         "entry_price": f(p.get("entryPrice")), "mark_price": abs(notional / amt) if amt else None,
                                         "unrealized_pl": f(p.get("unrealizedProfit")), "leverage": None,
                                         "stop_loss": stops.get(sym), "take_profit": takes.get(sym), "wallet": "futures"})
            if include_trades:
                for i in c.get(fut, "/fapi/v1/income", {"incomeType": "REALIZED_PNL", "limit": 100}):
                    out["trades"].append({"id": f"pnl-{i.get('tranId')}-{i.get('time')}", "symbol": i.get("symbol") or "?",
                                          "side": "close", "quantity": 0.0, "price": 0.0, "fee": None, "fee_currency": None,
                                          "realized_pl": f(i.get("income")), "pl_currency": i.get("asset"),
                                          "executed_at": iso_ms(i.get("time")), "kind": "trade"})
        except BrokerError as e:
            if e.code not in ("bad_key",):
                out["sections_failed"].append(f"futures: {e.message}")

        if include_trades:
            ranked = sorted((b for b in out["balances"] if b["wallet"] == "spot" and b["asset"] not in STABLES and b["value"]),
                            key=lambda b: -b["value"])[:8]
            for b in ranked:
                sym = b["asset"] + "USDT"
                try:
                    for t in c.get(spot, "/api/v3/myTrades", {"symbol": sym, "limit": 50}):
                        out["trades"].append({"id": f"spot-{t['id']}", "symbol": sym, "side": "buy" if t.get("isBuyer") else "sell",
                                              "quantity": f(t.get("qty"), 0.0), "price": f(t.get("price"), 0.0),
                                              "fee": f(t.get("commission")), "fee_currency": t.get("commissionAsset"),
                                              "realized_pl": None, "pl_currency": None, "executed_at": iso_ms(t.get("time")), "kind": "trade"})
                except BrokerError as e:
                    out["sections_failed"].append(f"trades {sym}: {e.message}")

    out["equity"] = round(spot_value + fut_equity, 2)
    stable_free = sum(b["free"] for b in out["balances"] if b["wallet"] == "spot" and b["asset"] in STABLES)
    out["available"] = round(stable_free + fut_avail, 2)
    out["margin_used"] = round(fut_margin, 2)
    out["unrealized_pl"] = round(fut_upl, 2)
    return out
