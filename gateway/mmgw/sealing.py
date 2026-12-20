"""Opening sealed broker keys. Only this gateway has the private key.
Format: base64 of a libsodium sealed box (X25519 + XSalsa20-Poly1305) around a JSON object."""
import base64
import hashlib
import json
import os

from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, SealedBox


def _private_key() -> PrivateKey:
    raw = os.environ.get("GATEWAY_PRIVATE_KEY", "")
    if not raw:
        raise RuntimeError("GATEWAY_PRIVATE_KEY is not set")
    return PrivateKey(base64.b64decode(raw))


def key_id() -> str:
    return hashlib.sha256(bytes(_private_key().public_key)).hexdigest()[:8]


def open_sealed(sealed: str) -> dict:
    try:
        data = json.loads(SealedBox(_private_key()).decrypt(base64.b64decode(sealed)))
    except (CryptoError, ValueError):
        raise ValueError("cannot open")
    if not isinstance(data, dict) or not data.get("api_key") or not data.get("api_secret"):
        raise ValueError("incomplete")
    return data
