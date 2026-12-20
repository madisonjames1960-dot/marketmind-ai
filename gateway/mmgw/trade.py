"""Phase 7: the gateway's ONLY trading actions. Spot, buy-only, no borrowing, no leverage.

open_protected  buy with USDT at market, then at once place a stop-loss SELL order at the exchange for the
                coins received, read it back to confirm it is there, and if it isn't, sell the coins again.
close           cancel the stop-loss order, then sell the coins at market.
status          is the stop-loss still waiting, did it fill, what is the price, how many coins are free.

There is no withdrawal, transfer, margin, futures or leverage code anywhere in the gateway, and every
request must be signed by the MarketMind backend. A hard cap on order size is set here too, so even a
bug in the main app can't send a big order."""
from __future__ import annotations

import os
import re
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from .common import BrokerError

SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,15}-?USDT$")
ACTIONS = ("open_protected", "close", "status")
STOP_LIMIT_GAP = Decimal("0.01")  # stop-limit fallback: sell limit 1% below the trigger


def max_order_usdt() -> float:
    try:
        return float(os.environ.get("GATEWAY_MAX_ORDER_USDT", "1000"))
    except ValueError:
        return 1000.0


def d(v) -> Decimal:
    return Decimal(str(v))


def floor_to(qty, step) -> Decimal:
    q, s = d(qty), d(step)
    if s <= 0:
        return q
    return (q / s).to_integral_value(rounding=ROUND_DOWN) * s


def round_to(price, tick) -> Decimal:
    p, t = d(price), d(tick)
    if t <= 0:
        return p
    return (p / t).to_integral_value(rounding=ROUND_HALF_UP) * t


def s(v: Decimal) -> str:
    """Plain decimal text without exponent, as exchanges want it."""
    out = format(v.normalize(), "f")
    return out


def validate(req: dict) -> dict:
    action = req.get("action")
    if action not in ACTIONS:
        raise BrokerError("bad_request", "Unknown trading action.")
    sym = str(req.get("symbol") or "")
    if not SYMBOL_RE.match(sym):
        raise BrokerError("bad_request", "Only USDT spot markets can be traded.")
    out = {"action": action, "symbol": sym, "client_id": re.sub(r"[^A-Za-z0-9]", "", str(req.get("client_id") or ""))[:30]}
    if action == "open_protected":
        try:
            amount, stop = float(req["quote_amount"]), float(req["stop_price"])
        except (KeyError, TypeError, ValueError):
            raise BrokerError("bad_request", "Missing amount or stop-loss.")
        if not (0 < amount <= max_order_usdt()):
            raise BrokerError("too_big", f"Order size must be between 0 and {max_order_usdt():g} USDT (gateway safety cap).")
        if stop <= 0:
            raise BrokerError("bad_request", "A stop-loss price is required.")
        out.update(quote_amount=amount, stop_price=stop)
    elif action == "close":
        try:
            qty = float(req["quantity"])
        except (KeyError, TypeError, ValueError):
            raise BrokerError("bad_request", "Missing quantity.")
        if qty <= 0:
            raise BrokerError("bad_request", "Quantity must be above zero.")
        out.update(quantity=qty, stop_order_id=str(req.get("stop_order_id") or "") or None)
    else:
        out.update(stop_order_id=str(req.get("stop_order_id") or "") or None)
    return out


def base_coin(sym: str) -> str:
    return sym.replace("-", "")[:-4]


def run(x, req: dict) -> dict:
    """x is an exchange adapter (see brokers/*_trade.py). Every step's outcome is reported back."""
    sym = req["symbol"]
    if req["action"] == "status":
        state, fill_price, fee = x.stop_state(sym, req.get("stop_order_id")) if req.get("stop_order_id") else ("missing", None, 0.0)
        return {"ok": True, "stop_status": state, "fill_price": fill_price, "fee_quote": fee, "price": x.price(sym),
                "free_base": x.free_base(sym)}

    if req["action"] == "close":
        if req.get("stop_order_id"):
            state, fill_price, fee = x.stop_state(sym, req["stop_order_id"])
            if state == "filled":  # the stop already sold the coins
                return {"ok": True, "avg_price": fill_price, "fee_quote": fee, "sold_qty": None, "message": "The stop-loss had already filled."}
            if state == "open":
                x.cancel_stop(sym, req["stop_order_id"])
        r = x.rules(sym)
        qty = floor_to(min(d(req["quantity"]), d(x.free_base(sym))), r["step"])
        if qty <= 0 or qty < d(r["min_qty"]):
            return {"ok": False, "error": "nothing_to_sell", "message": "No coins left to sell (they may have been sold already)."}
        sold, avg, fee = x.market_sell(sym, qty, req["client_id"] + "c")
        return {"ok": True, "sold_qty": float(sold), "avg_price": avg, "fee_quote": fee}

    # open_protected
    r = x.rules(sym)
    if req["quote_amount"] < r["min_notional"]:
        return {"ok": False, "error": "too_small", "message": f"The smallest order here is {r['min_notional']:g} USDT."}
    stop = round_to(req["stop_price"], r["tick"])
    buy = x.market_buy_quote(sym, d(req["quote_amount"]), req["client_id"] + "b")
    filled = d(buy["filled_qty"])
    if filled <= 0:
        return {"ok": False, "error": "not_filled", "message": "The buy order didn't fill.", "order_id": buy.get("order_id")}
    net = floor_to(filled - d(buy.get("fee_base") or 0), r["step"])
    out = {"ok": True, "order_id": buy.get("order_id"), "filled_qty": float(filled), "net_qty": float(net),
           "avg_price": buy["avg_price"], "fee_quote": float(buy.get("fee_quote") or 0), "stop_confirmed": False, "closed_again": False}
    problem = None
    try:
        if net <= 0 or net < d(r["min_qty"]):
            raise BrokerError("too_small", "Too few coins to place a stop-loss.")
        if d(buy["avg_price"]) <= stop:
            raise BrokerError("price_moved", "The price fell below the stop-loss during the buy.")
        stop_id = x.place_stop(sym, net, stop, r, req["client_id"] + "s")
        out["stop_order_id"] = stop_id
        out["stop_confirmed"] = x.stop_state(sym, stop_id)[0] == "open"
        if not out["stop_confirmed"]:
            problem = "The stop-loss order was not found after placing it."
    except BrokerError as e:
        problem = e.message
    if not out["stop_confirmed"]:
        out["message"] = problem
        try:
            if out.get("stop_order_id"):
                try:
                    x.cancel_stop(sym, out["stop_order_id"])
                except BrokerError:
                    pass
            qty = floor_to(min(net if net > 0 else filled, d(x.free_base(sym))), r["step"])
            sold, avg, fee = x.market_sell(sym, qty, req["client_id"] + "x")
            out.update(closed_again=True, close_avg_price=avg, close_fee_quote=fee)
        except BrokerError as e:
            out["message"] = f"{problem} Selling again also failed: {e.message}"
    return out
