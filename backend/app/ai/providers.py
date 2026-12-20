"""Model switchboard. Providers can be swapped with environment settings —
no code changes needed. Both providers support tool calling."""
import json
import time
from dataclasses import dataclass, field
from typing import Callable

import httpx

from app.core.config import Settings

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

    def run(self, system: str, messages: list[dict], tools: list, execute: Executor) -> ChatResult:  # pragma: no cover
        raise NotImplementedError


def _summarise_call(name: str, args: dict, result: dict) -> dict:
    data = result.get("data", result)
    ok = "error" not in data and data.get("available") is not False
    return {"name": name, "args": args, "ok": ok}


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

    def run(self, system, messages, tools, execute):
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

    def run(self, system, messages, tools, execute):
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
                try:
                    r = post_with_retry(client, f"{self.base_url}/chat/completions", headers={"authorization": f"Bearer {self.api_key}"}, json=body)
                except httpx.HTTPError as e:
                    raise ProviderError(f"Could not reach {self.name}: {type(e).__name__}") from e
                if r.status_code != 200:
                    raise ProviderError(f"{self.name} returned status {r.status_code}")
                data = r.json()
                usage = data.get("usage", {})
                result.input_tokens += usage.get("prompt_tokens") or 0
                result.output_tokens += usage.get("completion_tokens") or 0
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


class GeminiProvider(OpenAIProvider):
    """Google Gemini. If Google retires a model, the next one in the list is tried automatically."""
    name = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta/openai"
    FALLBACK_MODELS = ("gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash")

    def run(self, system, messages, tools, execute):
        models = [self.model] + [m for m in self.FALLBACK_MODELS if m != self.model]
        last: ProviderError | None = None
        for m in models:
            self.model = m
            try:
                return super().run(system, messages, tools, execute)
            except ProviderError as e:
                # 404: Google retired that model. Busy statuses: that model is overloaded right now.
                if not any(f"status {c}" in str(e) for c in (404, *BUSY_STATUSES)):
                    raise
                last = e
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
