"""MarketMind MT5 connector — runs on YOUR Windows PC, next to MetaTrader 5.

Every minute it:
  1. Reads your MT5 account (balance, equity, margin, open positions, pending orders, recent deals) and sends
     those numbers to MarketMind with your private connector code. This check-in is also MarketMind's
     SAFETY WATCHER: if it stops, real-money and automatic trading pause on their own.
  2. ONLY IF you allowed trading on this PC (you are asked once; it is saved in connector_config.json as
     "allow_trading"), it asks MarketMind for trades you approved in the app and carries them out:
       - every order is sent WITH its stop-loss and take-profit attached;
       - after the fill it reads the position back and checks the stop-loss is really there;
       - if the stop-loss is missing it tries to set it once more, and if that fails it closes the trade at once;
       - if the price has moved more than allowed since you approved, or the trade would be smaller than the
         broker's smallest size, it does NOT trade and tells MarketMind why.

What it never does:
  - It never sees or sends your MT5 password. It uses the MT5 terminal you are already logged into.
  - It never deposits, withdraws or moves money, and never changes anything you opened yourself.

Needs: Windows, MetaTrader 5 desktop open and logged in (with "Algo Trading" switched on if you allow trading),
Python 3.11 or 3.12 (64-bit). Start it with run_connector.bat."""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

VERSION = "2.0.0"
DEFAULT_URL = "https://marketmind-ai-weld.vercel.app"
EVERY_SECONDS = 60
MAGIC = 707007  # marks MarketMind's own MT5 trades
CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "connector_config.json")


def say(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def load_config(ask=input) -> dict:
    cfg = {}
    if os.path.exists(CONFIG):
        with open(CONFIG, encoding="utf-8") as fh:
            cfg = json.load(fh)
    changed = False
    if not cfg.get("code", "").startswith("mmc_"):
        print("\nPaste the connector code from MarketMind (Connections page). It starts with mmc_")
        code = ask("Code: ").strip()
        if not code.startswith("mmc_"):
            sys.exit("That does not look like a connector code. Copy it again from the Connections page.")
        cfg["code"] = code
        changed = True
    if "allow_trading" not in cfg:
        print("\nShould this PC place the trades you approve in MarketMind on this MT5 account?")
        print("Type YES to allow it. Anything else keeps the connector read-only (you can change it later in connector_config.json).")
        cfg["allow_trading"] = ask("Allow trading? ").strip().upper() == "YES"
        changed = True
    cfg.setdefault("url", DEFAULT_URL)
    if changed:
        with open(CONFIG, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
        say("Settings saved on this PC (connector_config.json). Keep that file private.")
    return cfg


def nt(x) -> dict:
    return x._asdict() if hasattr(x, "_asdict") else dict(x)


def collect(mt5, first_run: bool, allow_trading: bool) -> dict:
    info = mt5.account_info()
    if info is None:
        raise RuntimeError(f"MT5 gave no account info ({mt5.last_error()}). Is the terminal logged in?")
    a = nt(info)
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=30 if first_run else 3)
    deals = mt5.history_deals_get(since, now + timedelta(days=1)) or ()
    positions = mt5.positions_get() or ()
    orders = mt5.orders_get() or ()
    keep_a = ("login", "server", "company", "currency", "balance", "equity", "margin", "margin_free", "profit",
              "leverage", "trade_mode", "trade_allowed")
    keep_p = ("ticket", "symbol", "type", "volume", "price_open", "price_current", "sl", "tp", "profit", "swap", "magic", "comment")
    keep_o = ("ticket", "symbol", "type", "volume_current", "price_open", "sl", "time_setup")
    keep_d = ("ticket", "position_id", "symbol", "type", "entry", "volume", "price", "commission", "swap", "fee", "profit", "time")
    term = mt5.terminal_info()
    acct = {k: a.get(k) for k in keep_a}
    # trading needs BOTH the account and the terminal's "Algo Trading" button to allow it
    acct["trade_allowed"] = bool(a.get("trade_allowed")) and bool(term and nt(term).get("trade_allowed"))
    return {
        "connector_version": VERSION,
        "trading_allowed_in_connector": bool(allow_trading),
        "account": acct,
        "positions": [{k: nt(p).get(k) for k in keep_p} for p in positions][:500],
        "orders": [{k: nt(o).get(k) for k in keep_o} for o in orders][:500],
        "deals": [{k: nt(d).get(k) for k in keep_d} for d in deals][-1000:],
    }


def http(cfg: dict, method: str, path: str, payload: dict | None = None) -> tuple[int, str]:
    req = urllib.request.Request(cfg["url"].rstrip("/") + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers={"content-type": "application/json",
                                                         "authorization": "Bearer " + cfg["code"],
                                                         "user-agent": f"MarketMind-MT5-Connector/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


# ------------------------------------------------------------------ carrying out approved trades

def find_symbol(mt5, name: str) -> str | None:
    """The broker's own name for a pair: EURUSD, or with extra letters like EURUSDm / EURUSD.pro."""
    if mt5.symbol_info(name) is not None:
        mt5.symbol_select(name, True)
        return name
    for s in sorted(mt5.symbols_get(f"{name}*") or (), key=lambda s: len(nt(s)["name"])):
        n = nt(s)["name"]
        if n.upper().startswith(name.upper()) and mt5.symbol_select(n, True):
            return n
    return None


def filling(mt5, info: dict) -> int:
    fm = info.get("filling_mode") or 0
    if fm & 1:
        return mt5.ORDER_FILLING_FOK
    if fm & 2:
        return mt5.ORDER_FILLING_IOC
    return mt5.ORDER_FILLING_RETURN


def lots_for_risk(info: dict, price: float, stop: float, risk: float) -> tuple[float, float]:
    """(lots, loss per lot at the stop). Rounded DOWN to the broker's lot step, so risk is never above the limit."""
    tick_size = info.get("trade_tick_size") or info.get("point") or 0.00001
    tick_value = info.get("trade_tick_value_loss") or info.get("trade_tick_value") or 0
    if not tick_value or not tick_size:
        return 0.0, 0.0
    loss_per_lot = abs(price - stop) / tick_size * tick_value
    if loss_per_lot <= 0:
        return 0.0, 0.0
    step = info.get("volume_step") or 0.01
    raw = risk / loss_per_lot
    lots = math.floor(raw / step + 1e-9) * step
    lots = min(lots, info.get("volume_max") or lots)
    return round(lots, 8), loss_per_lot


def _our_position(mt5, symbol: str, comment: str, order_ticket):
    for p in mt5.positions_get(symbol=symbol) or ():
        d = nt(p)
        if d.get("magic") == MAGIC and (d.get("comment") == comment or d.get("ticket") == order_ticket or d.get("identifier") == order_ticket):
            return d
    return None


def _close(mt5, pos: dict, comment: str) -> dict:
    tick = nt(mt5.symbol_info_tick(pos["symbol"]))
    info = nt(mt5.symbol_info(pos["symbol"]))
    buy = pos["type"] == 0
    r = mt5.order_send({"action": mt5.TRADE_ACTION_DEAL, "symbol": pos["symbol"], "volume": pos["volume"], "position": pos["ticket"],
                        "type": mt5.ORDER_TYPE_SELL if buy else mt5.ORDER_TYPE_BUY, "price": tick["bid"] if buy else tick["ask"],
                        "deviation": 30, "magic": MAGIC, "comment": comment[:31], "type_time": mt5.ORDER_TIME_GTC,
                        "type_filling": filling(mt5, info)})
    rr = nt(r) if r is not None else {}
    ok = rr.get("retcode") in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED)
    return {"ok": ok, "price": rr.get("price"), "retcode": rr.get("retcode"),
            "message": None if ok else f"MT5 refused the close (code {rr.get('retcode')}: {rr.get('comment')})."}


def open_trade(mt5, o: dict, account_currency: str) -> dict:
    sym = find_symbol(mt5, o["symbol"])
    if not sym:
        return {"ok": False, "message": f"This broker has no symbol like {o['symbol']}."}
    if (o.get("currency") or account_currency).upper() != (account_currency or "").upper():
        return {"ok": False, "message": "The account currency changed since the trade was approved."}
    info = nt(mt5.symbol_info(sym))
    if info.get("trade_mode") == 0:  # SYMBOL_TRADE_MODE_DISABLED
        return {"ok": False, "message": f"{sym} can't be traded on this account right now."}
    tick = nt(mt5.symbol_info_tick(sym))
    buy = o["side"] == "buy"
    price = tick["ask"] if buy else tick["bid"]
    ref = o.get("reference_price") or price
    if ref and abs(price - ref) / ref * 100 > (o.get("max_price_move_pct") or 0.3):
        return {"ok": False, "message": f"The price moved too far since you approved ({ref} → {price}). Not traded."}
    sl, tp = float(o["stop_loss"]), float(o["take_profit"])
    if (buy and not (sl < price < tp)) or (not buy and not (tp < price < sl)):
        return {"ok": False, "message": "The price is already past the stop-loss or target. Not traded."}
    min_dist = (info.get("trade_stops_level") or 0) * (info.get("point") or 0)
    if min_dist and (abs(price - sl) < min_dist or abs(tp - price) < min_dist):
        return {"ok": False, "message": "The broker needs the stop-loss and target further from the price. Not traded."}
    lots, per_lot = lots_for_risk(info, price, sl, float(o["risk_amount"]))
    vmin = info.get("volume_min") or 0.01
    if lots < vmin:
        return {"ok": False, "message": f"Too small: the smallest trade ({vmin} lot) would risk about {vmin * per_lot:.2f} "
                                        f"{account_currency}, more than the {o['risk_amount']} allowed. Not traded."}
    comment = str(o.get("comment") or "MarketMind")[:31]
    r = mt5.order_send({"action": mt5.TRADE_ACTION_DEAL, "symbol": sym, "volume": lots, "type": mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL,
                        "price": price, "sl": sl, "tp": tp, "deviation": 20, "magic": MAGIC, "comment": comment,
                        "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling(mt5, info)})
    rr = nt(r) if r is not None else {}
    if rr.get("retcode") not in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED):
        return {"ok": False, "retcode": rr.get("retcode"), "message": f"MT5 refused the order (code {rr.get('retcode')}: {rr.get('comment')})."}
    time.sleep(0.5)
    pos = _our_position(mt5, sym, comment, rr.get("order"))
    if not pos:
        return {"ok": False, "retcode": rr.get("retcode"),
                "message": "MT5 accepted the order but the position wasn't found. Check MT5 now."}
    out = {"ok": True, "ticket": pos["ticket"], "symbol": sym, "volume": pos["volume"], "price": pos["price_open"],
           "stop_loss": pos.get("sl") or None, "retcode": rr.get("retcode")}
    if not pos.get("sl"):  # the stop-loss must be at the broker: try once more, then close
        mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "symbol": sym, "position": pos["ticket"], "sl": sl, "tp": tp, "magic": MAGIC})
        time.sleep(0.5)
        pos = _our_position(mt5, sym, comment, rr.get("order")) or pos
    if pos.get("sl"):
        out.update(stop_confirmed=True, stop_loss=pos["sl"])
        return out
    c = _close(mt5, pos, "MM no stop")
    out.update(stop_confirmed=False, closed_again=c["ok"], close_price=c.get("price"))
    return out


def close_trade(mt5, o: dict) -> dict:
    found = [nt(p) for p in (mt5.positions_get(ticket=int(o["ticket"])) or ())] if o.get("ticket") else []
    if not found:
        return {"ok": False, "message": "The position is no longer open in MT5."}
    pos = found[0]
    if pos.get("magic") != MAGIC:
        return {"ok": False, "message": "That position wasn't opened by MarketMind, so it's left alone."}
    c = _close(mt5, pos, str(o.get("comment") or "MM close"))
    if c["ok"]:
        c["profit"] = round((pos.get("profit") or 0) + (pos.get("swap") or 0), 2)
    return c


def do_orders(mt5, cfg: dict, account_currency: str) -> None:
    status, text = http(cfg, "GET", "/api/connector/mt5/orders")
    if status != 200:
        say(f"Couldn't fetch approved trades ({status}).")
        return
    body = json.loads(text or "{}")
    for o in body.get("orders") or []:
        try:
            res = open_trade(mt5, o, account_currency) if o["action"] == "open" else close_trade(mt5, o)
        except Exception as e:  # never leave MarketMind without an answer
            res = {"ok": False, "message": f"Connector error: {type(e).__name__}: {e}"[:400]}
        say(("Trade done: " if res.get("ok") else "Trade NOT done: ") + json.dumps({k: v for k, v in res.items() if v is not None})[:300])
        http(cfg, "POST", f"/api/connector/mt5/orders/{o['id']}/result", res)


def main() -> None:
    once = "--once" in sys.argv
    cfg = load_config()
    try:
        import MetaTrader5 as mt5
    except ImportError:
        sys.exit("The MetaTrader5 package is missing. Start the connector with run_connector.bat.")
    mode = "TRADING ALLOWED (approved trades only)" if cfg.get("allow_trading") else "read-only"
    say(f"MarketMind MT5 connector {VERSION} — {mode}. Sending to {cfg['url']}")
    first, wait = True, EVERY_SECONDS
    while True:
        try:
            if not mt5.initialize(**({"path": cfg["terminal_path"]} if cfg.get("terminal_path") else {})):
                raise RuntimeError(f"Could not attach to MetaTrader 5 ({mt5.last_error()}). Open MT5 and log in.")
            payload = collect(mt5, first, cfg.get("allow_trading"))
            status, text = http(cfg, "POST", "/api/connector/mt5/push", payload)
            if status == 200:
                body = json.loads(text or "{}")
                if body.get("ok"):
                    a = payload["account"]
                    say(f"Sent: equity {a['equity']:.2f} {a['currency']}, {len(payload['positions'])} open position(s).")
                    first, wait = False, EVERY_SECONDS
                    if cfg.get("allow_trading"):
                        if not a.get("trade_allowed"):
                            say("Trading is allowed here, but MT5's Algo Trading button is off, so no trades can be placed.")
                        else:
                            do_orders(mt5, cfg, a.get("currency") or "")
                else:
                    say("MarketMind says: " + str(body.get("message")))
            elif status == 401:
                sys.exit("MarketMind did not recognise the code. Make a new code on the Connections page, then delete "
                         "connector_config.json and start again.")
            elif status == 429:
                wait = EVERY_SECONDS
            else:
                say(f"MarketMind answered {status}: {text[:200]}")
                wait = min(wait * 2, 600)
        except (urllib.error.URLError, TimeoutError) as e:
            say(f"No internet or MarketMind unreachable ({e}). Trying again soon.")
            wait = min(wait * 2, 600)
        except RuntimeError as e:
            say(str(e))
            wait = min(wait * 2, 300)
        if once:
            return
        time.sleep(wait)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        say("Stopped.")
