"""MarketMind MT5 connector — runs on YOUR Windows PC, next to MetaTrader 5.

Every minute it:
  1. Reads your MT5 account (balance, equity, positions, orders, recent deals) and sends it to MarketMind.
     This check-in is also MarketMind's safety watcher: if it stops, real-money and automatic trading pause.
  2. ONLY IF you allowed trading in connector_config.json ("trading": true) AND switched trading on for this
     account in MarketMind's Risk Centre: places the trades you approved in the app, each with its stop-loss
     sent in the same order. It then checks the stop really sits at your broker; if not, it closes the trade
     at once. It also puts back a stop-loss if one goes missing on a trade MarketMind opened.

It never sees or sends your MT5 password, never withdraws money, and never places a trade you didn't approve
(or, in Fully Autonomous mode on a DEMO account, a trade the risk engine didn't pass).

Needs: Windows, MetaTrader 5 desktop open and logged in (Tools > Options > Expert Advisors > allow algorithmic
trading, only if you want trading), Python 3.11 or 3.12 (64-bit). Start it with run_connector.bat."""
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
MAGIC = 770077  # marks trades MarketMind opened
CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "connector_config.json")


def say(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def save_config(cfg: dict) -> None:
    with open(CONFIG, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)


def load_config() -> dict:
    cfg = {}
    if os.path.exists(CONFIG):
        with open(CONFIG, encoding="utf-8") as fh:
            cfg = json.load(fh)
    changed = False
    if not str(cfg.get("code", "")).startswith("mmc_"):
        print("\nPaste the connector code from MarketMind (Connections page). It starts with mmc_")
        code = input("Code: ").strip()
        if not code.startswith("mmc_"):
            sys.exit("That does not look like a connector code. Copy it again from the Connections page.")
        cfg["code"], changed = code, True
    if "trading" not in cfg:
        print("\nShould this PC place the trades you APPROVE in MarketMind on this MT5 account?")
        print("Type yes to allow. Anything else = read-only (you can change it later in connector_config.json).")
        cfg["trading"], changed = input("Allow trading? ").strip().lower() == "yes", True
    cfg.setdefault("url", DEFAULT_URL)
    if changed:
        save_config(cfg)
        say("Settings saved on this PC (connector_config.json). Keep that file private.")
    return cfg


def nt(x) -> dict:
    return x._asdict() if hasattr(x, "_asdict") else dict(x)


# ------------------------------------------------------------------ reading

def collect(mt5, first_run: bool, trading: bool) -> dict:
    info = mt5.account_info()
    if info is None:
        raise RuntimeError(f"MT5 gave no account info ({mt5.last_error()}). Is the terminal logged in?")
    a = nt(info)
    now = datetime.now(timezone.utc)
    deals = mt5.history_deals_get(now - timedelta(days=30 if first_run else 3), now + timedelta(days=1)) or ()
    keep_a = ("login", "server", "company", "currency", "balance", "equity", "margin", "margin_free", "profit",
              "leverage", "trade_mode", "trade_allowed")
    keep_p = ("ticket", "symbol", "type", "volume", "price_open", "price_current", "sl", "tp", "profit", "swap")
    keep_o = ("ticket", "symbol", "type", "volume_current", "price_open", "sl", "time_setup")
    keep_d = ("ticket", "symbol", "type", "entry", "volume", "price", "commission", "swap", "fee", "profit", "time", "position_id")
    return {
        "connector_version": VERSION, "trading_enabled": bool(trading),
        "account": {k: a.get(k) for k in keep_a},
        "positions": [{k: nt(p).get(k) for k in keep_p} for p in (mt5.positions_get() or ())][:500],
        "orders": [{k: nt(o).get(k) for k in keep_o} for o in (mt5.orders_get() or ())][:500],
        "deals": [{k: nt(d).get(k) for k in keep_d} for d in deals][-1000:],
    }


def post(cfg: dict, path: str, payload: dict) -> tuple[int, str]:
    req = urllib.request.Request(cfg["url"].rstrip("/") + path, data=json.dumps(payload).encode(), method="POST",
                                 headers={"content-type": "application/json", "authorization": "Bearer " + cfg["code"],
                                          "user-agent": f"MarketMind-MT5-Connector/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


# ------------------------------------------------------------------ trading (only when allowed on both sides)

def find_symbol(mt5, name: str):
    """MarketMind says EURUSD; brokers may call it EURUSD, EURUSD.m, EURUSDpro…"""
    info = mt5.symbol_info(name)
    if info is None:
        cands = [s for s in (mt5.symbols_get(f"*{name}*") or ()) if s.name.upper().startswith(name.upper())]
        cands.sort(key=lambda s: len(s.name))
        info = cands[0] if cands else None
    if info is None:
        return None
    if not info.visible:
        mt5.symbol_select(info.name, True)
    return mt5.symbol_info(info.name)


def lots_for_risk(info, price: float, sl: float, risk_money: float) -> float:
    tick_value = getattr(info, "trade_tick_value_loss", 0) or info.trade_tick_value
    loss_per_lot = abs(price - sl) / info.trade_tick_size * tick_value
    if loss_per_lot <= 0:
        return 0.0
    step = info.volume_step or 0.01
    lots = math.floor(risk_money / loss_per_lot / step + 1e-9) * step  # round DOWN: never more risk than approved
    return round(min(lots, info.volume_max), 8)


def filling(mt5, info) -> int:
    fm = getattr(info, "filling_mode", 0)
    if fm & 2:
        return mt5.ORDER_FILLING_IOC
    if fm & 1:
        return mt5.ORDER_FILLING_FOK
    return mt5.ORDER_FILLING_RETURN


def my_position(mt5, cid: str, symbol: str):
    for p in mt5.positions_get(symbol=symbol) or ():
        if p.magic == MAGIC and p.comment == cid:
            return p
    return None


def close_ticket(mt5, ticket: int):
    pos = (mt5.positions_get(ticket=ticket) or (None,))[0]
    if pos is None:
        return None, "Position not found (maybe already closed)."
    tick = mt5.symbol_info_tick(pos.symbol)
    buy = pos.type == mt5.POSITION_TYPE_BUY
    req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": pos.symbol, "volume": pos.volume, "position": pos.ticket,
           "type": mt5.ORDER_TYPE_SELL if buy else mt5.ORDER_TYPE_BUY, "price": tick.bid if buy else tick.ask,
           "deviation": 30, "magic": MAGIC, "comment": "MarketMind close", "type_filling": filling(mt5, mt5.symbol_info(pos.symbol))}
    r = mt5.order_send(req)
    if r is None or r.retcode != mt5.TRADE_RETCODE_DONE:
        return None, f"Close refused ({getattr(r, 'retcode', None)} {getattr(r, 'comment', mt5.last_error())})"
    return {"price": r.price, "profit": pos.profit + pos.swap}, None


def open_order(mt5, o: dict) -> dict:
    cid = o["client_order_id"]
    info = find_symbol(mt5, o["symbol"])
    if info is None:
        return {"ok": False, "error": f"Your broker has no symbol like {o['symbol']}."}
    existing = my_position(mt5, cid, info.name)  # never place the same order twice
    if existing is None:
        acct = mt5.account_info()
        tick = mt5.symbol_info_tick(info.name)
        buy = o["side"] == "buy"
        price = tick.ask if buy else tick.bid
        if abs(price - o["ref_price"]) / o["ref_price"] * 100 > o["max_deviation_pct"]:
            return {"ok": False, "error": f"Price moved too far since approval ({price} vs {o['ref_price']}). Not placed."}
        sl, tp = o["stop_loss"], o["take_profit"]
        if (buy and not sl < price < tp) or (not buy and not tp < price < sl):
            return {"ok": False, "error": "Stop-loss or target is on the wrong side of the current price. Not placed."}
        lots = lots_for_risk(info, price, sl, o["risk_amount"])
        if lots < info.volume_min:
            return {"ok": False, "error": f"Too small: {o['risk_amount']} {o.get('currency', '')} at risk is below the broker's smallest size "
                                          f"({info.volume_min} lot) for {info.name}."}
        otype = mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL
        margin = mt5.order_calc_margin(otype, info.name, lots, price)
        if margin is None or margin > acct.margin_free:
            return {"ok": False, "error": "Not enough free margin."}
        if o.get("max_notional") is not None and margin * (acct.leverage or 1) > o["max_notional"] * 1.0001:
            return {"ok": False, "error": "This trade would need leverage, which is switched off in your MarketMind settings."}
        req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": info.name, "volume": lots, "type": otype, "price": price,
               "sl": round(sl, info.digits), "tp": round(tp, info.digits), "deviation": 20, "magic": MAGIC, "comment": cid,
               "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling(mt5, info)}
        r = mt5.order_send(req)
        if r is None or r.retcode not in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED):
            return {"ok": False, "error": f"MT5 refused the order ({getattr(r, 'retcode', None)} {getattr(r, 'comment', mt5.last_error())})."}
        for _ in range(6):
            existing = my_position(mt5, cid, info.name)
            if existing:
                break
            time.sleep(0.5)
        if existing is None:
            return {"ok": False, "error": "MT5 accepted the order but no position appeared. Check the terminal."}
    pos = existing
    if not pos.sl:  # the stop must sit at the broker: try once more, else close at once
        mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "symbol": pos.symbol, "position": pos.ticket,
                        "sl": round(o["stop_loss"], info.digits), "tp": round(o["take_profit"], info.digits)})
        pos = (mt5.positions_get(ticket=pos.ticket) or (pos,))[0]
    if not pos.sl:
        close_ticket(mt5, pos.ticket)
        return {"ok": True, "closed_for_safety": True, "ticket": pos.ticket, "broker_symbol": pos.symbol}
    tick_value = getattr(info, "trade_tick_value_loss", 0) or info.trade_tick_value
    return {"ok": True, "ticket": pos.ticket, "broker_symbol": pos.symbol, "volume": pos.volume,
            "units": pos.volume * info.trade_contract_size, "price": pos.price_open, "sl": pos.sl, "sl_confirmed": True,
            "risk_money": round(abs(pos.price_open - pos.sl) / info.trade_tick_size * tick_value * pos.volume, 2)}


def do_work(mt5, cfg: dict, work: dict) -> None:
    if not work or not work.get("trading_allowed"):
        return
    for a in work.get("actions") or []:
        if a.get("type") == "set_stop":
            pos = (mt5.positions_get(ticket=int(a["ticket"])) or (None,))[0]
            if pos is not None:
                digits = mt5.symbol_info(pos.symbol).digits
                r = mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "symbol": pos.symbol, "position": pos.ticket,
                                    "sl": round(a["stop_loss"], digits), "tp": round(a.get("take_profit") or 0, digits)})
                say(f"Put back the stop-loss on {pos.symbol}: {'done' if r is not None and r.retcode == mt5.TRADE_RETCODE_DONE else 'FAILED'}")
    for o in work.get("orders") or []:
        try:
            if o["action"] == "open":
                res = open_order(mt5, o)
            else:
                done, err = close_ticket(mt5, int(o["ticket"]))
                res = {"ok": done is not None, "error": err, **(done or {})}
        except Exception as e:  # report, never retry automatically
            res = {"ok": False, "error": f"Connector error: {type(e).__name__}: {e}"[:400]}
        res["client_order_id"] = o["client_order_id"]
        status, text = post(cfg, "/api/connector/mt5/result", res)
        say(f"{o['action'].title()} {o.get('symbol') or o.get('ticket')}: {'done' if res.get('ok') else res.get('error')}"
            + ("" if status == 200 else f" (MarketMind answered {status})"))


# ------------------------------------------------------------------ main loop

def main() -> None:
    once = "--once" in sys.argv
    cfg = load_config()
    try:
        import MetaTrader5 as mt5
    except ImportError:
        sys.exit("The MetaTrader5 package is missing. Start the connector with run_connector.bat.")
    say(f"MarketMind MT5 connector {VERSION} — trading {'ALLOWED (approved trades only)' if cfg.get('trading') else 'OFF (read-only)'}. "
        f"Sending to {cfg['url']}")
    first, wait = True, EVERY_SECONDS
    while True:
        try:
            if not mt5.initialize(**({"path": cfg["terminal_path"]} if cfg.get("terminal_path") else {})):
                raise RuntimeError(f"Could not attach to MetaTrader 5 ({mt5.last_error()}). Open MT5 and log in.")
            payload = collect(mt5, first, cfg.get("trading", False))
            status, text = post(cfg, "/api/connector/mt5/push", payload)
            if status == 200:
                body = json.loads(text or "{}")
                if body.get("ok"):
                    a = payload["account"]
                    say(f"Sent: equity {a['equity']:.2f} {a['currency']}, {len(payload['positions'])} open position(s).")
                    first, wait = False, EVERY_SECONDS
                    do_work(mt5, cfg, body.get("work") or {})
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
