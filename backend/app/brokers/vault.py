"""Sealing broker keys. This app holds only the gateway's PUBLIC key: it can lock a key away
but can never open it again. Keys are sealed the moment they arrive and never stored or logged in the clear."""
import base64
import hashlib
import json

from nacl.public import PublicKey, SealedBox

from app.core.config import get_settings


class VaultNotReady(Exception):
    pass


def _public_key() -> PublicKey:
    raw = get_settings().gateway_public_key
    if not raw:
        raise VaultNotReady("The broker gateway is not set up yet.")
    return PublicKey(base64.b64decode(raw))


def key_id() -> str:
    return hashlib.sha256(bytes(_public_key())).hexdigest()[:8]


def seal(api_key: str, api_secret: str, passphrase: str | None = None) -> str:
    payload = {"api_key": api_key, "api_secret": api_secret}
    if passphrase:
        payload["passphrase"] = passphrase
    return base64.b64encode(SealedBox(_public_key()).encrypt(json.dumps(payload).encode())).decode()
