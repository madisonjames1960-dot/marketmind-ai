"""Direct calls to Google Gemini for the Academy: reading videos and scanned PDFs,
writing notes, and making search vectors (embeddings).

Everything sent here is the user's own material. Replies are treated as untrusted
text: they are only stored and shown, never run."""
import base64
import time

import httpx

from app.ai.providers import GeminiProvider
from app.core.config import get_settings

API = "https://generativelanguage.googleapis.com/v1beta"
EMBED_DIM = 768
CALL_TIMEOUT = 95.0  # the website's proxy gives each request 120 s, so one call must finish well inside that

# Tests set this to a fake transport so no real internet is used.
HTTP_TRANSPORT: httpx.BaseTransport | None = None


class GeminiError(Exception):
    def __init__(self, message: str, kind: str = "error", status: int | None = None):
        super().__init__(message)
        self.kind = kind  # error | quota | busy | not_found | bad_request | blocked
        self.status = status


def configured() -> bool:
    return bool(get_settings().gemini_api_key)


def _models() -> list[str]:
    first = get_settings().gemini_model
    models = [first] + [m for m in GeminiProvider.FALLBACK_MODELS if m != first]
    from app.ai.providers import _MODEL_HEALTH, monotonic
    now = monotonic()
    live = [m for m in models if not (_MODEL_HEALTH.get(m, ("ok", 0))[0] == "retired" and _MODEL_HEALTH[m][1] > now)]
    return live or models  # skip models the chat already found retired


def _post(path: str, body: dict, timeout: float = CALL_TIMEOUT) -> dict:
    key = get_settings().gemini_api_key
    if not key:
        raise GeminiError("The AI (Gemini) is not connected.", "not_configured")
    try:
        with httpx.Client(timeout=timeout, transport=HTTP_TRANSPORT) as c:
            r = c.post(f"{API}/{path}", headers={"x-goog-api-key": key, "content-type": "application/json"}, json=body)
    except httpx.TimeoutException as e:
        raise GeminiError("The AI took too long to answer.", "timeout") from e
    except httpx.HTTPError as e:
        raise GeminiError(f"Could not reach the AI ({type(e).__name__}).") from e
    if r.status_code == 200:
        return r.json()
    try:
        msg = (r.json().get("error") or {}).get("message", "")
    except Exception:
        msg = ""
    kind = {429: "quota", 404: "not_found", 400: "bad_request", 403: "blocked",
            500: "busy", 502: "busy", 503: "busy", 504: "busy"}.get(r.status_code, "error")
    raise GeminiError(f"Gemini returned status {r.status_code}. {msg[:300]}".strip(), kind, r.status_code)


def generate(parts: list[dict], system: str, *, json_out: bool = False, max_tokens: int = 16000, video: bool = False) -> tuple[str, str, dict]:
    """Returns (text, model used, usage). Tries the next model if Google has retired one
    or says a model is too busy right now (status 5xx)."""
    cfg: dict = {"temperature": 0.2, "maxOutputTokens": max_tokens}
    if json_out:
        cfg["responseMimeType"] = "application/json"
    if video:
        cfg["mediaResolution"] = "MEDIA_RESOLUTION_LOW"  # ~100 tokens per second of video instead of ~300
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": parts}], "generationConfig": cfg}
    last: GeminiError | None = None
    for m in _models():
        try:
            data = _post(f"models/{m}:generateContent", body)
        except GeminiError as e:
            if e.kind in ("not_found", "busy"):
                last = e if (last is None or last.kind != "busy") else last
                continue
            raise
        cands = data.get("candidates") or []
        if not cands:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no answer")
            raise GeminiError(f"The AI gave no answer ({reason}).", "blocked")
        text = "".join(p.get("text", "") for p in (cands[0].get("content") or {}).get("parts", []) if not p.get("thought"))
        usage = data.get("usageMetadata") or {}
        return text, m, {"in": usage.get("promptTokenCount") or 0, "out": usage.get("candidatesTokenCount") or 0,
                         "finish": cands[0].get("finishReason")}
    raise last or GeminiError("No Gemini model available.", "not_found")


def youtube_part(video_id: str, start_s: int | None = None, end_s: int | None = None) -> dict:
    part: dict = {"fileData": {"fileUri": f"https://www.youtube.com/watch?v={video_id}"}}
    if start_s is not None:
        part["videoMetadata"] = {"startOffset": f"{start_s}s", "endOffset": f"{end_s}s"}
    return part


def pdf_part(data: bytes) -> dict:
    return {"inlineData": {"mimeType": "application/pdf", "data": base64.b64encode(data).decode()}}


def embed(texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """One vector per text (768 numbers each). Raises GeminiError(kind='quota') on the free-tier limit."""
    model = get_settings().gemini_embedding_model
    body = {"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": t[:8000]}]}, "taskType": task,
                          "outputDimensionality": EMBED_DIM} for t in texts]}
    data = _post(f"models/{model}:batchEmbedContents", body, timeout=60.0)
    vecs = [e.get("values") or [] for e in data.get("embeddings") or []]
    if len(vecs) != len(texts) or any(len(v) != EMBED_DIM for v in vecs):
        raise GeminiError("The AI returned search vectors of the wrong size.")
    return vecs


def embed_query(text: str) -> list[float] | None:
    """Vector for a search question, or None if the AI is unavailable (word search still works)."""
    if not configured():
        return None
    try:
        return embed([text], "RETRIEVAL_QUERY")[0]
    except GeminiError:
        return None


def timed(fn, *a, **kw):
    t = time.perf_counter()
    out = fn(*a, **kw)
    return out, int((time.perf_counter() - t) * 1000)
