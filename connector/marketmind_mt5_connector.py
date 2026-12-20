"""MarketMind MT5 connector — runs on YOUR Windows PC, next to MetaTrader 5.

What it does, every minute:
  1. Reads your MT5 account: balance, equity, margin, open positions, pending orders, recent deals.
  2. Sends those numbers to MarketMind using your private connector code.

What it never does:
  - It never places, changes or closes a trade (it does not call order_send at all).
  - It never sees or sends your MT5 password. It reads from the MT5 terminal you are already logged into.

Needs: Windows, MetaTrader 5 desktop open and logged in, Python 3.11 or 3.12 (64-bit).
Start it with run_connector.bat (it installs what it needs the first time)."""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

VERSION = "1.0.0"
DEFAULT_URL = "https://marketmind-ai-weld.vercel.app"
EVERY_SECONDS = 60
CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "connector_config.json")


def say(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def load_config() -> dict:
    cfg = {}
    if os.path.exists(CONFIG):
        with open(CONFIG, encoding="utf-8") as fh:
            cfg = json.load(fh)
    if not cfg.get("code", "").startswith("mmc_"):
        print("\nPaste the connector code from MarketMind (Connections page). It starts with mmc_")
        code = input("Code: ").strip()
        if not code.startswith("mmc_"):
            sys.exit("That does not look like a connector code. Copy it again from the Connections page.")
        cfg["code"] = code
        cfg.setdefault("url", DEFAULT_URL)
        with open(CONFIG, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
        say("Code saved on this PC (connector_config.json). Keep that file private.")
    cfg.setdefault("url", DEFAULT_URL)
    return cfg


def nt(x) -> dict:
    return x._asdict() if hasattr(x, "_asdict") else dict(x)


def collect(mt5, first_run: bool) -> dict:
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
    keep_p = ("ticket", "symbol", "type", "volume", "price_open", "price_current", "sl", "tp", "profit", "swap")
    keep_o = ("ticket", "symbol", "type", "volume_current", "price_open", "sl", "time_setup")
    keep_d = ("ticket", "symbol", "type", "entry", "volume", "price", "commission", "swap", "fee", "profit", "time")
    return {
        "connector_version": VERSION,
        "account": {k: a.get(k) for k in keep_a},
        "positions": [{k: nt(p).get(k) for k in keep_p} for p in positions][:500],
        "orders": [{k: nt(o).get(k) for k in keep_o} for o in orders][:500],
        "deals": [{k: nt(d).get(k) for k in keep_d} for d in deals][-1000:],
    }


def send(cfg: dict, payload: dict) -> tuple[int, str]:
    req = urllib.request.Request(cfg["url"].rstrip("/") + "/api/connector/mt5/push", data=json.dumps(payload).encode(),
                                 method="POST", headers={"content-type": "application/json",
                                                         "authorization": "Bearer " + cfg["code"],
                                                         "user-agent": f"MarketMind-MT5-Connector/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def main() -> None:
    once = "--once" in sys.argv
    cfg = load_config()
    try:
        import MetaTrader5 as mt5
    except ImportError:
        sys.exit("The MetaTrader5 package is missing. Start the connector with run_connector.bat.")
    say(f"MarketMind MT5 connector {VERSION} — read-only. Sending to {cfg['url']}")
    first, wait = True, EVERY_SECONDS
    while True:
        try:
            if not mt5.initialize(**({"path": cfg["terminal_path"]} if cfg.get("terminal_path") else {})):
                raise RuntimeError(f"Could not attach to MetaTrader 5 ({mt5.last_error()}). Open MT5 and log in.")
            payload = collect(mt5, first)
            status, text = send(cfg, payload)
            if status == 200:
                body = json.loads(text or "{}")
                if body.get("ok"):
                    a = payload["account"]
                    say(f"Sent: equity {a['equity']:.2f} {a['currency']}, {len(payload['positions'])} open position(s).")
                    first, wait = False, EVERY_SECONDS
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
