"""MarketMind broker gateway (Frankfurt).

Why it exists: Binance and Bybit block US servers, and the main app runs in the US. This small
service runs in Frankfurt and is the ONLY place where broker keys can be opened.

What it can do: read balances, positions, open orders and recent fills (/v1/read), and, since Phase 7,
three spot trading actions (/v1/trade): buy with a stop-loss placed and confirmed at the exchange, close,
and check the stop-loss. Buy-only, no borrowing, no leverage, a hard size cap, and NO withdrawal or
transfer code anywhere. It has no database access, stores nothing, and never logs keys or request bodies."""
import json
import logging
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import auth, sealing, trade
from .brokers import binance, binance_trade, bybit, bybit_trade, okx, okx_trade
from .common import BrokerError

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("gateway")

READERS = {"binance": binance.read, "bybit": bybit.read, "okx": okx.read}
TRADERS = {"binance": binance_trade, "bybit": bybit_trade, "okx": okx_trade}

app = FastAPI(title="MarketMind broker gateway", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.get("/health")
def health():
    ok = bool(os.environ.get("GATEWAY_PRIVATE_KEY")) and len(os.environ.get("GATEWAY_SECRET", "")) >= 32
    return {"ok": ok, "region": os.environ.get("VERCEL_REGION", "local"), "key_id": sealing.key_id() if ok else None}


@app.post("/v1/read")
async def read(request: Request):
    body = await request.body()
    if not auth.verify(request.headers.get("x-mm-timestamp"), request.headers.get("x-mm-signature"), body):
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    try:
        req = json.loads(body)
        provider, env = req["provider"], req["environment"]
        assert provider in READERS and env in ("demo", "live")
    except Exception:
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
    try:
        creds = sealing.open_sealed(req["sealed"])
    except (ValueError, KeyError):
        return {"ok": False, "error": "cannot_open", "message": "The saved key could not be opened. Please enter it again."}
    try:
        data = READERS[provider](creds, env, include_trades=bool(req.get("include_trades", True)))
    except BrokerError as e:
        log.info(json.dumps({"event": "read_failed", "provider": provider, "env": env, "code": e.code}))
        return {"ok": False, "error": e.code, "message": e.message}
    except Exception as e:  # network trouble etc. Message never includes the key.
        log.info(json.dumps({"event": "read_crashed", "provider": provider, "env": env, "type": type(e).__name__}))
        return {"ok": False, "error": "unreachable", "message": f"Could not reach {provider.title()} right now ({type(e).__name__}). Try again in a minute."}
    finally:
        creds = None  # noqa: F841
    if data["permissions"].get("withdraw"):
        return {"ok": False, "error": "withdraw_enabled", "permissions": data["permissions"],
                "message": "This key is allowed to WITHDRAW money. MarketMind refuses keys like this. Delete the key at "
                           f"{provider.title()} and create a new one with withdrawals switched off (read-only is best)."}
    log.info(json.dumps({"event": "read_ok", "provider": provider, "env": env, "positions": len(data["positions"]),
                         "failed_sections": len(data["sections_failed"])}))
    return {"ok": True, "data": data}


@app.post("/v1/trade")
async def trade_action(request: Request):
    body = await request.body()
    if not auth.verify(request.headers.get("x-mm-timestamp"), request.headers.get("x-mm-signature"), body):
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    try:
        raw = json.loads(body)
        provider, env = raw["provider"], raw["environment"]
        assert provider in TRADERS and env in ("demo", "live")
    except Exception:
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
    try:
        req = trade.validate(raw)
    except BrokerError as e:
        return {"ok": False, "error": e.code, "message": e.message}
    try:
        creds = sealing.open_sealed(raw["sealed"])
    except (ValueError, KeyError):
        return {"ok": False, "error": "cannot_open", "message": "The saved key could not be opened. Please enter it again."}
    mod = TRADERS[provider]
    try:
        with mod.client() as http:
            result = trade.run(mod.adapter(http, creds, env), req)
    except BrokerError as e:
        log.info(json.dumps({"event": "trade_failed", "provider": provider, "env": env, "action": req["action"], "code": e.code}))
        return {"ok": False, "error": e.code, "message": e.message}
    except Exception as e:  # network trouble: the result is unknown, and the backend treats it that way
        log.info(json.dumps({"event": "trade_crashed", "provider": provider, "env": env, "action": req["action"],
                             "type": type(e).__name__}))
        return {"ok": False, "error": "unreachable", "unknown_result": req["action"] != "status",
                "message": f"Lost contact with {provider.title()} ({type(e).__name__}). Check the account before trying again."}
    finally:
        creds = None  # noqa: F841
    log.info(json.dumps({"event": "trade_ok", "provider": provider, "env": env, "action": req["action"],
                         "ok": result.get("ok"), "stop_confirmed": result.get("stop_confirmed")}))
    return result
