"""MarketMind broker gateway (Frankfurt).

Why it exists: Binance and Bybit block US servers, and the main app runs in the US. This small
service runs in Frankfurt and is the ONLY place where broker keys can be opened.

What it can do: read balances, positions, open orders and fills; open a 1× position WITH a stop-loss held at the
exchange (closed at once if the stop can't be confirmed); close a position. It cannot withdraw or transfer money.
It has no database access, stores nothing, and never logs keys or request bodies."""
import json
import logging
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import auth, sealing, trade
from .brokers import binance, bybit, okx
from .common import BrokerError

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("gateway")

READERS = {"binance": binance.read, "bybit": bybit.read, "okx": okx.read}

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


@app.post("/v1/order")
async def order(request: Request):
    body = await request.body()
    if not auth.verify(request.headers.get("x-mm-timestamp"), request.headers.get("x-mm-signature"), body):
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    try:
        req = json.loads(body)
        provider, env, o = req["provider"], req["environment"], req["order"]
        assert provider in READERS and env in ("demo", "live") and o["action"] in ("open", "close")
        assert isinstance(o["symbol"], str) and o["symbol"].replace("-", "").isalnum()
        if o["action"] == "open":
            assert o["side"] in ("buy", "sell") and float(o["quantity"]) > 0 and float(o["ref_price"]) > 0
            sl, tp, ref = float(o["stop_loss"]), float(o["take_profit"]), float(o["ref_price"])
            # the gateway re-checks the stop itself: never open without a stop on the losing side
            assert (sl < ref < tp) if o["side"] == "buy" else (tp < ref < sl)
            assert str(o["client_order_id"]).isalnum() and len(o["client_order_id"]) <= 30
    except Exception:
        return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
    try:
        creds = sealing.open_sealed(req["sealed"])
    except (ValueError, KeyError):
        return {"ok": False, "error": "cannot_open", "message": "The saved key could not be opened. Please enter it again."}
    try:
        result = trade.run(provider, env, creds, o)
    except BrokerError as e:
        log.info(json.dumps({"event": "order_failed", "provider": provider, "env": env, "action": o["action"], "code": e.code}))
        return {"ok": False, "error": e.code, "message": e.message}
    except Exception as e:
        log.info(json.dumps({"event": "order_crashed", "provider": provider, "env": env, "type": type(e).__name__}))
        return {"ok": False, "error": "unknown", "message": f"No clear answer from {provider.title()} ({type(e).__name__}). "
                "MarketMind will not resend it; the next sync shows what happened."}
    finally:
        creds = None  # noqa: F841
    log.info(json.dumps({"event": "order_ok", "provider": provider, "env": env, "action": o["action"],
                         "stop_verified": result.get("stop_verified"), "closed_for_safety": result.get("closed_for_safety", False)}))
    return {"ok": True, "result": result}
