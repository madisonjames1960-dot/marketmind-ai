"""Only the MarketMind backend may call the gateway: each request is signed with a shared secret
(HMAC-SHA256 of 'timestamp.body') and must be less than 60 seconds old."""
import hashlib
import hmac
import os
import time

MAX_AGE = 60


def sign(secret: str, ts: str, body: bytes) -> str:
    return hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()


def verify(ts: str | None, signature: str | None, body: bytes) -> bool:
    secret = os.environ.get("GATEWAY_SECRET", "")
    if not secret or len(secret) < 32 or not ts or not signature:
        return False
    try:
        if abs(time.time() - int(ts)) > MAX_AGE:
            return False
    except ValueError:
        return False
    return hmac.compare_digest(sign(secret, ts, body), signature)
