"""Talking to the Frankfurt broker gateway. Every request is signed and time-stamped."""
import hashlib
import hmac
import json
import time

import httpx

from app.core.config import get_settings


class GatewayUnavailable(Exception):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.gateway_url and len(s.gateway_secret) >= 32 and s.gateway_public_key)


def _sign(secret: str, ts: str, body: bytes) -> str:
    return hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()


def read_account(provider: str, environment: str, sealed: str, include_trades: bool = True) -> dict:
    """Returns the gateway's answer: {"ok": True, "data": {...}} or {"ok": False, "error": code, "message": text}."""
    s = get_settings()
    if not configured():
        raise GatewayUnavailable("The broker gateway is not set up yet.")
    body = json.dumps({"provider": provider, "environment": environment, "sealed": sealed,
                       "include_trades": include_trades}).encode()
    ts = str(int(time.time()))
    try:
        r = httpx.post(s.gateway_url.rstrip("/") + "/v1/read", content=body, timeout=httpx.Timeout(55.0, connect=10.0),
                       headers={"content-type": "application/json", "x-mm-timestamp": ts,
                                "x-mm-signature": _sign(s.gateway_secret, ts, body)})
    except httpx.HTTPError as e:
        raise GatewayUnavailable(f"The broker gateway could not be reached ({type(e).__name__}).") from None
    if r.status_code == 401:
        raise GatewayUnavailable("The broker gateway refused our signature. The shared secret may not match.")
    if r.status_code >= 500:
        raise GatewayUnavailable(f"The broker gateway had a problem (HTTP {r.status_code}).")
    try:
        return r.json()
    except ValueError:
        raise GatewayUnavailable("The broker gateway gave an unreadable answer.") from None


def health() -> dict:
    s = get_settings()
    try:
        r = httpx.get(s.gateway_url.rstrip("/") + "/health", timeout=15.0)
        return r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise GatewayUnavailable(f"The broker gateway could not be reached ({type(e).__name__}).") from None


def send_order(provider: str, environment: str, sealed: str, order: dict) -> dict:
    """Open (with a broker-held stop) or close a position through the Frankfurt gateway. Never retried."""
    s = get_settings()
    if not configured():
        raise GatewayUnavailable("The broker gateway is not set up yet.")
    body = json.dumps({"provider": provider, "environment": environment, "sealed": sealed, "order": order}).encode()
    ts = str(int(time.time()))
    try:
        r = httpx.post(s.gateway_url.rstrip("/") + "/v1/order", content=body, timeout=httpx.Timeout(55.0, connect=10.0),
                       headers={"content-type": "application/json", "x-mm-timestamp": ts,
                                "x-mm-signature": _sign(s.gateway_secret, ts, body)})
    except httpx.HTTPError as e:
        raise GatewayUnavailable(f"No answer from the broker gateway ({type(e).__name__}).") from None
    if r.status_code == 401:
        raise GatewayUnavailable("The broker gateway refused our signature.")
    if r.status_code == 400:
        return {"ok": False, "error": "bad_request", "message": "The gateway refused the order details (stop-loss or size not valid)."}
    try:
        return r.json()
    except ValueError:
        raise GatewayUnavailable(f"The broker gateway gave an unreadable answer (HTTP {r.status_code}).") from None
