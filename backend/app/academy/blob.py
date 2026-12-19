"""Private Vercel Blob store for original files. Only the backend and the website's
upload route hold the store key; files are never public."""
import base64
import hashlib
import hmac
import json
import re
import time
from urllib.parse import quote, urlparse

import httpx

from app.core.config import get_settings

API = "https://vercel.com/api/blob"
API_VERSION = "13"

# Tests set this to a fake transport.
HTTP_TRANSPORT: httpx.BaseTransport | None = None


class BlobError(Exception):
    pass


def _token() -> str:
    return get_settings().blob_read_write_token


def configured() -> bool:
    return bool(_token())


def store_id() -> str:
    parts = _token().split("_")  # vercel_blob_rw_<storeId>_<secret>
    return parts[3] if len(parts) > 4 else ""


def user_prefix(user_id) -> str:
    return f"academy/{user_id}/"


def is_ours(url: str, user_id) -> bool:
    """True only for a private blob in OUR store, inside this user's folder."""
    try:
        u = urlparse(url)
    except ValueError:
        return False
    sid = store_id().lower()
    return (u.scheme == "https" and bool(sid) and u.hostname == f"{sid}.private.blob.vercel-storage.com"
            and u.path.lstrip("/").startswith(user_prefix(user_id)) and ".." not in u.path)


def _headers(extra: dict | None = None) -> dict:
    return {"authorization": f"Bearer {_token()}", "x-api-version": API_VERSION, "x-vercel-blob-store-id": store_id(), **(extra or {})}


def put(pathname: str, data: bytes, content_type: str) -> str:
    """Saves a private file and returns its URL."""
    if not configured():
        raise BlobError("The file store is not connected.")
    safe = re.sub(r"[^A-Za-z0-9._/-]", "_", pathname)
    try:
        with httpx.Client(timeout=60.0, transport=HTTP_TRANSPORT) as c:
            r = c.put(f"{API}/?pathname={quote(safe)}", content=data,
                      headers=_headers({"x-vercel-blob-access": "private", "x-add-random-suffix": "1", "x-content-type": content_type}))
    except httpx.HTTPError as e:
        raise BlobError(f"Could not reach the file store ({type(e).__name__}).") from e
    if r.status_code != 200:
        raise BlobError(f"The file store returned status {r.status_code}.")
    return r.json()["url"]


def get(url: str, max_bytes: int) -> bytes:
    """Downloads a private file, refusing anything bigger than max_bytes."""
    if not configured():
        raise BlobError("The file store is not connected.")
    try:
        with httpx.Client(timeout=60.0, transport=HTTP_TRANSPORT) as c, c.stream("GET", url, headers={"authorization": f"Bearer {_token()}"}) as r:
            if r.status_code != 200:
                raise BlobError(f"The file store returned status {r.status_code}.")
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise BlobError("The file is bigger than the limit.")
            return bytes(buf)
    except httpx.HTTPError as e:
        raise BlobError(f"Could not reach the file store ({type(e).__name__}).") from e


def delete(urls: list[str]) -> None:
    if not urls or not configured():
        return
    try:
        with httpx.Client(timeout=30.0, transport=HTTP_TRANSPORT) as c:
            r = c.post(f"{API}/delete", json={"urls": urls}, headers=_headers({"content-type": "application/json"}))
    except httpx.HTTPError as e:
        raise BlobError(f"Could not reach the file store ({type(e).__name__}).") from e
    if r.status_code != 200:
        raise BlobError(f"The file store returned status {r.status_code}.")


ALLOWED_UPLOAD_TYPES = ["application/pdf", "text/plain", "text/markdown", "text/csv", "application/vnd.ms-excel"]


def client_token(pathname: str, max_bytes: int, minutes: int = 10) -> str:
    """A short-lived permission for the browser to upload ONE file to this exact folder,
    signed with the store key (same format as Vercel's own @vercel/blob library).
    The store key itself never leaves the server."""
    tok = _token()
    payload = base64.b64encode(json.dumps({
        "allowedContentTypes": ALLOWED_UPLOAD_TYPES, "maximumSizeInBytes": max_bytes, "addRandomSuffix": True,
        "pathname": pathname, "validUntil": int((time.time() + minutes * 60) * 1000),
    }, separators=(",", ":")).encode()).decode()
    sig = hmac.new(tok.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"vercel_blob_client_{store_id()}_" + base64.b64encode(f"{sig}.{payload}".encode()).decode()
