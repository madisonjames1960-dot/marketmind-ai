"""Model switchboard. Providers can be swapped with environment settings —
no code changes needed. Both providers support tool calling."""
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Callable

import httpx

from app.core.config import Settings

log = logging.getLogger("marketmind")

MAX_TOOL_ROUNDS = 6
BUSY_STATUSES = (429, 500, 502, 503, 504)
BUSY_WAITS = (2, 5)  # seconds to wait before each retry when the AI service says it is busy
sleep = time.sleep  # replaced in tests


def post_with_retry(client: httpx.Client, url: str, **kwargs) -> httpx.Response:
    """POST, and retry a couple of times if the AI service is briefly busy or down."""
    r = client.post(url, **kwargs)
    for wait in BUSY_WAITS:
        if r.status_code not in BUSY_STATUSES:
            break
        sleep(wait)
        r = client.post(url, **kwargs)
    return r


# Sent with the last round so the model answers from what it has instead of asking for more tools.
FINAL_ROUND_NOTE = ("MarketMind note: no more tool calls are possible for this question. Answer now using only the tool results above. "
                    "Say plainly if something you needed was not found.")

# execute(name, args) -> result dict
Executor = Callable[[str, dict], dict]


class ProviderError(Exception):
    pass


@dataclass
class ChatResult:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: list[dict] = field(default_factory=list)  # [{"name", "args", "ok"}]


class Provider:
    name = "base"
    model = ""

    def run(self, system: str, messages: list[dict], tools: list, execute: Executor,
            on_text: Callable[[str], None] | None = None) -> ChatResult:  # pragma: no cover
        """on_text, when given, receives the answer's words as they are written (providers that can't stream ignore it)."""
        raise NotImplementedError


def _summarise_call(name: str, args: dict, result: dict) -> dict:
    data = result.get("data", result)
    ok = "error" not in data and data.get("available") is not False
    out = {"name": name, "args": args, "ok": ok}
    if isinstance(data, dict) and data.get("proposal_id"):  # the chat shows Approve / Reject buttons for this idea
        out["proposal_id"] = str(data["proposal_id"])
    return out


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str, timeout: float, transport: httpx.BaseTransport | None = None):
        self.api_key, self.model, self.timeout, self.transport = api_key, model, timeout, transport

    def _post(self, client: httpx.Client, body: dict) -> dict:
        try:
            r = post_with_retry(client, "https://api.anthropic.com/v1/messages",
                            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                            json=body)
        except httpx.HTTPError as e:
            raise ProviderError(f"Could not reach Anthropic: {type(e).__name__}") from e
        if r.status_code != 200:
            raise ProviderError(f"Anthropic returned status {r.status_code}")
        return r.json()

    def run(self, system, messages, tools, execute, on_text=None):
        spec = [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]
        convo = list(messages)
        result = ChatResult("", self.name, self.model)
        with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
            for i in range(MAX_TOOL_ROUNDS + 1):
                body = {"model": self.model, "max_tokens": 2000, "system": system, "messages": convo}
                if spec:
                    body["tools"] = spec
                    if i == MAX_TOOL_ROUNDS:
                        body["tool_choice"] = {"type": "none"}
                data = self._post(client, body)
                usage = data.get("usage", {})
                result.input_tokens += usage.get("input_tokens") or 0
                result.output_tokens += usage.get("output_tokens") or 0
                content = data.get("content", [])
                uses = [b for b in content if b.get("type") == "tool_use"]
                if data.get("stop_reason") != "tool_use" or not uses:
                    result.text = "".join(b.get("text", "") for b in content if b.get("type") == "text").strip()
                    return result
                if len(result.tool_calls) >= MAX_TOOL_ROUNDS * 4:
                    break
                convo.append({"role": "assistant", "content": content})
                outputs = []
                for u in uses:
                    out = execute(u["name"], u.get("input") or {})
                    result.tool_calls.append(_summarise_call(u["name"], u.get("input") or {}, out))
                    outputs.append({"type": "tool_result", "tool_use_id": u["id"], "content": json.dumps(out, default=str)[:20000]})
                if i + 1 == MAX_TOOL_ROUNDS:
                    outputs.append({"type": "text", "text": FINAL_ROUND_NOTE})
                convo.append({"role": "user", "content": outputs})
        result.text = "I used several tools but could not finish the answer. Please ask a narrower question."
        return result


class OpenAIProvider(Provider):
    """OpenAI chat format. Also used for Google Gemini through its OpenAI-compatible endpoint."""
    name = "openai"
    base_url = "https://api.openai.com/v1"

    def __init__(self, api_key: str, model: str, timeout: float, transport: httpx.BaseTransport | None = None):
        self.api_key, self.model, self.timeout, self.transport = api_key, model, timeout, transport

    def _complete(self, client: httpx.Client, body: dict, on_text: Callable[[str], None] | None = None) -> dict:
        """One model call (with a short retry if the service is briefly busy)."""
        try:
            r = post_with_retry(client, f"{self.base_url}/chat/completions", headers={"authorization": f"Bearer {self.api_key}"},
                                json={**body, "model": self.model})
        except httpx.HTTPError as e:
            raise ProviderError(f"Could not reach {self.name}: {type(e).__name__}") from e
        if r.status_code != 200:
            raise ProviderError(f"{self.name} returned status {r.status_code}")
        return r.json()

    def run(self, system, messages, tools, execute, on_text=None):
        spec = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}} for t in tools]
        convo = [{"role": "system", "content": system}, *messages]
        result = ChatResult("", self.name, self.model)
        with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
            for i in range(MAX_TOOL_ROUNDS + 1):
                body = {"model": self.model, "max_tokens": 2000, "messages": convo}
                if spec:
                    body["tools"] = spec
                    if i == MAX_TOOL_ROUNDS:
                        body["tool_choice"] = "none"
                        body["messages"] = [*convo, {"role": "user", "content": FINAL_ROUND_NOTE}]
                data = self._complete(client, body, on_text)
                usage = data.get("usage") or {}
                result.input_tokens += usage.get("prompt_tokens") or 0
                result.output_tokens += usage.get("completion_tokens") or 0
                result.model = self.model
                msg = data["choices"][0]["message"]
                calls = msg.get("tool_calls") or []
                if not calls:
                    result.text = (msg.get("content") or "").strip()
                    return result
                convo.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
                for c in calls:
                    try:
                        args = json.loads(c["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    out = execute(c["function"]["name"], args)
                    result.tool_calls.append(_summarise_call(c["function"]["name"], args, out))
                    convo.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(out, default=str)[:20000]})
        result.text = "I used several tools but could not finish the answer. Please ask a narrower question."
        return result


# What this server has learned about each Gemini model, kept while the server stays warm:
# {model: ("retired" | "busy", until_monotonic_seconds)}. Retired models are skipped for hours, busy ones for a minute.
_MODEL_HEALTH: dict[str, tuple[str, float]] = {}
_EFFORT_STEP: dict[str, int] = {}  # model -> index into GeminiProvider.EFFORTS that it accepted last
RETIRED_FOR_S = 6 * 3600
BUSY_FOR_S = 90
monotonic = time.monotonic  # replaced in tests


def _read_stream(r: httpx.Response, on_text: Callable[[str], None]) -> dict:
    """Reads an OpenAI-style streamed answer ("data: {...}" lines), passes each piece of text on as it arrives, and
    rebuilds the same shape a normal answer has, so the tool rounds work the same way."""
    text: list[str] = []
    calls: dict = {}
    usage: dict = {}
    for line in r.iter_lines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        chunk = json.loads(payload)
        if chunk.get("usage"):
            usage = chunk["usage"]
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                text.append(delta["content"])
                on_text(delta["content"])
            for tc in delta.get("tool_calls") or []:
                key = tc.get("index") if tc.get("index") is not None else (tc.get("id") or len(calls))
                slot = calls.setdefault(key, {"id": None, "type": "function", "function": {"name": "", "arguments": ""}})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["function"]["name"] = fn["name"]
                if fn.get("arguments"):
                    slot["function"]["arguments"] += fn["arguments"]
                for k, v in tc.items():
                    # keep anything else Google sends with the call (Gemini 3 needs its thought signature back next round)
                    if k not in ("index", "id", "type", "function") and v is not None:
                        slot[k] = {**slot[k], **v} if isinstance(v, dict) and isinstance(slot.get(k), dict) else v
    tool_calls = []
    for n, c in enumerate(calls.values()):
        c["id"] = c["id"] or f"call_{n}"
        tool_calls.append(c)
    return {"choices": [{"message": {"content": "".join(text) or None, "tool_calls": tool_calls or None}}], "usage": usage}


_AVAILABLE: tuple[list[str] | None, float] | None = None  # (model names Google lists for this key, until)


def _is_plain_flash(name: str) -> bool:
    """A normal numbered Gemini flash chat model like gemini-3.9-flash (not image, speech, live, lite or preview extras)."""
    return re.fullmatch(r"gemini-\d+(\.\d+)?-flash", name) is not None


def reset_model_health() -> None:
    global _AVAILABLE
    _AVAILABLE = None
    _MODEL_HEALTH.clear()
    _EFFORT_STEP.clear()


class GeminiProvider(OpenAIProvider):
    """Google Gemini. Each call goes to the first model that is not known to be retired or busy; if Google says a model
    is retired (404), busy (429/5xx) or it doesn't answer in time, the SAME call moves straight to the next model
    (no waiting, and the tool rounds already done are kept). Thinking is set low, because long thinking made answers slow."""
    name = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta/openai"
    # Lighter "lite" models come last: quicker and with their own free-tier limits, used when every flash model is busy.
    FALLBACK_MODELS = ("gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash",
                       "gemini-3.5-flash-lite")
    # Least thinking first (3 Flash: minimal level; 2.5: 1,024-token budget). A model that refuses a setting gets the next one;
    # None means no setting at all, the last resort.
    EFFORTS = ("minimal", "low", None)
    ALL_BUSY_WAIT = 2  # seconds, once, when every model said it was busy
    CALL_TIMEOUT = 35.0  # a model that takes longer than this is treated as busy and the next one is asked

    def __init__(self, api_key: str, model: str, timeout: float, transport: httpx.BaseTransport | None = None):
        super().__init__(api_key, model, min(timeout, self.CALL_TIMEOUT), transport)

    STREAM_START_TIMEOUT = 25.0  # a streamed answer that hasn't started in this time counts as busy
    FAST_MODELS = ("gemini-3.5-flash-lite",)  # tried first when fast_first is set (simple lessons don't need the bigger model)
    fast_first = False

    def _available(self, client: httpx.Client) -> list[str] | None:
        """The chat models this key can use, asked once per warm server (None if Google wouldn't say)."""
        global _AVAILABLE
        if _AVAILABLE is not None and _AVAILABLE[1] > monotonic():
            return _AVAILABLE[0]
        names: list[str] | None = None
        try:
            r = client.get(f"{self.base_url}/models", headers={"authorization": f"Bearer {self.api_key}"}, timeout=10)
            if r.status_code == 200:
                names = sorted({str(m.get("id", "")).removeprefix("models/") for m in r.json().get("data") or []} - {""})
        except (httpx.HTTPError, ValueError):
            names = None
        _AVAILABLE = (names, monotonic() + (RETIRED_FOR_S if names else BUSY_FOR_S))
        log.info("gemini models", extra={"extra_fields": {"models": [n for n in (names or []) if "gemini" in n]}})
        return names

    def _order(self, client: httpx.Client | None = None) -> list[str]:
        now = monotonic()
        models = [self.model] + [m for m in self.FALLBACK_MODELS if m != self.model]
        if self.fast_first:
            models = list(self.FAST_MODELS) + [m for m in models if m not in self.FAST_MODELS]
        names = self._available(client) if client is not None else None
        if names:
            # skip models Google no longer offers, and add any newer plain "flash" chat models it does offer
            listed = [m for m in models if m in names]
            newer = sorted((n for n in names if _is_plain_flash(n) and n not in models),
                           key=lambda n: [int(x) for x in re.findall(r"\d+", n)], reverse=True)
            models = (listed + newer) or models
        fresh, busy = [], []
        for m in models:
            state, until = _MODEL_HEALTH.get(m, ("ok", 0.0))
            if until <= now:
                fresh.append(m)
            elif state == "busy":
                busy.append(m)
        return fresh + busy  # retired models are left out until their time is up

    def _post(self, client: httpx.Client, send: dict, on_text: Callable[[str], None] | None) -> tuple[int, dict | None]:
        """One request to one model. With on_text the answer is streamed and each piece is passed on as it arrives."""
        url, headers = f"{self.base_url}/chat/completions", {"authorization": f"Bearer {self.api_key}"}
        if on_text is None:
            r = client.post(url, headers=headers, json=send)
            return r.status_code, (r.json() if r.status_code == 200 else None)
        with client.stream("POST", url, headers=headers, json={**send, "stream": True},
                           timeout=httpx.Timeout(min(self.timeout, self.STREAM_START_TIMEOUT))) as r:
            if r.status_code != 200:
                r.read()
                return r.status_code, None
            return 200, _read_stream(r, on_text)

    def _complete(self, client: httpx.Client, body: dict, on_text: Callable[[str], None] | None = None) -> dict:
        last: ProviderError | None = None
        spoke = {"yes": False}  # once words have been shown, a failure can't be handed to another model

        def emit(piece: str) -> None:
            spoke["yes"] = True
            on_text(piece)  # type: ignore[misc]

        for attempt in range(2):
            order = self._order(client)
            if not order:
                break
            for m in order:
                step = _EFFORT_STEP.get(m, 0)
                started = monotonic()
                try:
                    while True:
                        send = {**body, "model": m}
                        if self.EFFORTS[step] is not None:
                            send["reasoning_effort"] = self.EFFORTS[step]
                        status, data = self._post(client, send, emit if on_text else None)
                        if status == 400 and self.EFFORTS[step] is not None:
                            # this model doesn't take that thinking setting: try the next one, and remember what works
                            step += 1
                            _EFFORT_STEP[m] = step
                            continue
                        break
                except httpx.TimeoutException as e:
                    log.info("ai call", extra={"extra_fields": {"model": m, "status": "timeout", "ms": int((monotonic() - started) * 1000)}})
                    if spoke["yes"]:
                        raise ProviderError("gemini stopped part-way through the answer") from e
                    _MODEL_HEALTH[m] = ("busy", monotonic() + BUSY_FOR_S)
                    last = ProviderError(f"Could not reach gemini: {type(e).__name__}")
                    continue
                except (httpx.HTTPError, ValueError) as e:
                    raise ProviderError(f"Could not reach gemini: {type(e).__name__}") from e
                ms = int((monotonic() - started) * 1000)
                if status == 200 and data is not None:
                    self.model = m
                    usage = data.get("usage") or {}
                    log.info("ai call", extra={"extra_fields": {
                        "model": m, "status": 200, "ms": ms, "stream": on_text is not None, "effort": self.EFFORTS[step],
                        "in_tokens": usage.get("prompt_tokens"), "out_tokens": usage.get("completion_tokens"),
                        "thinking_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")}})
                    return data
                log.info("ai call", extra={"extra_fields": {"model": m, "status": status, "ms": ms}})
                if status == 404:
                    _MODEL_HEALTH[m] = ("retired", monotonic() + RETIRED_FOR_S)
                elif status in BUSY_STATUSES:
                    _MODEL_HEALTH[m] = ("busy", monotonic() + BUSY_FOR_S)
                elif status != 400:
                    raise ProviderError(f"gemini returned status {status}")
                # 400 with every thinking setting: this model won't take this conversation (e.g. another model's tool
                # round); the next model may, so carry on without marking this one
                last = ProviderError(f"gemini returned status {status}")
            if attempt == 0:
                sleep(self.ALL_BUSY_WAIT)
                for m, (state, _) in list(_MODEL_HEALTH.items()):
                    if state == "busy":
                        del _MODEL_HEALTH[m]  # give busy models one more chance
        raise last or ProviderError("No Gemini model available")


def build_provider(s: Settings, transport: httpx.BaseTransport | None = None) -> Provider | None:
    """Returns None when no AI key is configured (setup mode)."""
    choice = s.ai_provider.lower()
    if choice in ("anthropic", "auto") and s.anthropic_api_key:
        return AnthropicProvider(s.anthropic_api_key, s.anthropic_model, s.ai_timeout_seconds, transport)
    if choice in ("openai", "auto") and s.openai_api_key:
        return OpenAIProvider(s.openai_api_key, s.openai_model, s.ai_timeout_seconds, transport)
    if choice in ("gemini", "auto") and s.gemini_api_key:
        return GeminiProvider(s.gemini_api_key, s.gemini_model, s.ai_timeout_seconds, transport)
    return None
