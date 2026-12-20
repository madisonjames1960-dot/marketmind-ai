import json

import httpx
from sqlalchemy import text

from app.ai.agents import route
from app.ai.providers import AnthropicProvider, OpenAIProvider
from app.ai.router import get_provider
from app.core.db import engine
from app.main import app
from tests.conftest import register


def test_routing_is_predictable():
    assert route("Which market should I focus on this week?") == "global_market"
    assert route("Is this new pump.fun token a honeypot?") == "meme_coin"
    assert route("What will the Fed do with interest rates?") == "forex_macro"
    assert route("Compare gold with Bitcoin") == "crypto"
    assert route("How big should my position size be?") == "risk"
    assert route("Backtest an EMA crossover strategy") == "quant"
    assert route("What are people saying on Reddit about Solana?") == "social"
    assert route("Buy now 0.1 BTC") == "execution"
    assert route("Hello there") == "orchestrator"
    assert route("Tell me about Nvidia earnings") == "equity_etf"
    assert route("If I don't know how to place trade where can I ask?") == "tutor"
    assert route("What is a pip? Explain it simply") == "tutor"


def test_setup_mode_reply_is_honest_and_saved(logged_in):
    r = logged_in.post("/api/ai/chat", json={"message": "Which market should I focus on this week?"})
    assert r.status_code == 200
    data = r.json()
    assert data["reply"]["is_setup_mode"] is True
    assert "Setup mode" in data["reply"]["content"]
    assert data["reply"]["agent_name"] == "Global Market Analyst"
    assert data["conversation"]["title"].startswith("Which market")
    conv = logged_in.get(f"/api/ai/conversations/{data['conversation']['id']}").json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    with engine.connect() as c:
        assert c.execute(text("select status from model_invocations")).scalar() == "setup_mode"


def _anthropic_mock(captured):
    def handler(request: httpx.Request):
        captured.append(json.loads(request.content))
        assert request.headers["x-api-key"] == "test-key"
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Gold is a safe-haven asset."}],
                                         "usage": {"input_tokens": 120, "output_tokens": 9}})
    return httpx.MockTransport(handler)


def test_real_provider_path_with_history_and_logging(logged_in):
    captured = []
    provider = AnthropicProvider("test-key", "claude-test", 10, _anthropic_mock(captured))
    app.dependency_overrides[get_provider] = lambda: provider
    r1 = logged_in.post("/api/ai/chat", json={"message": "Why is gold moving?"}).json()
    assert r1["reply"]["content"] == "Gold is a safe-haven asset." and r1["reply"]["is_setup_mode"] is False
    r2 = logged_in.post("/api/ai/chat", json={"message": "And silver?", "conversation_id": r1["conversation"]["id"]}).json()
    assert r2["conversation"]["id"] == r1["conversation"]["id"]
    second = captured[1]
    assert [m["role"] for m in second["messages"]] == ["user", "assistant", "user"]
    assert "USE YOUR TOOLS" in second["system"] and "Forex & Macro Analyst" in second["system"]
    assert {t["name"] for t in second["tools"]} >= {"get_market_quote", "get_portfolio", "calculate_position_size", "web_search", "check_meme_token", "search_news"}
    assert "simple, everyday words" in second["system"]
    with engine.connect() as c:
        row = c.execute(text("select provider, model, status, input_tokens from model_invocations order by created_at desc limit 1")).first()
    assert tuple(row) == ("anthropic", "claude-test", "ok", 120)


def test_provider_failure_returns_clear_error_and_is_logged(logged_in):
    provider = AnthropicProvider("test-key", "claude-test", 10, httpx.MockTransport(lambda r: httpx.Response(500)))
    app.dependency_overrides[get_provider] = lambda: provider
    r = logged_in.post("/api/ai/chat", json={"message": "hello"})
    assert r.status_code == 502 and "saved" in r.json()["detail"]
    with engine.connect() as c:
        assert c.execute(text("select status from model_invocations")).scalar() == "error"
        assert c.execute(text("select count(*) from ai_messages where role='user'")).scalar() == 1


def test_openai_adapter():
    def handler(request):
        body = json.loads(request.content)
        assert body["messages"][0]["role"] == "system"
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}})
    res = OpenAIProvider("k", "gpt-test", 5, httpx.MockTransport(handler)).run("sys", [{"role": "user", "content": "hi"}], [], lambda n, a: {})
    assert res.text == "ok" and res.input_tokens == 5


def test_users_cannot_see_each_others_chats(client):
    register(client)
    conv_id = client.post("/api/ai/chat", json={"message": "private question"}).json()["conversation"]["id"]
    client.cookies.clear()
    register(client, email="other@example.com")
    assert client.get(f"/api/ai/conversations/{conv_id}").status_code == 404
    assert client.get("/api/ai/conversations").json() == []
    assert client.post("/api/ai/chat", json={"message": "x", "conversation_id": conv_id}).status_code == 404
    assert client.delete(f"/api/ai/conversations/{conv_id}").status_code == 404


def test_delete_conversation(logged_in):
    cid = logged_in.post("/api/ai/chat", json={"message": "hi"}).json()["conversation"]["id"]
    assert logged_in.delete(f"/api/ai/conversations/{cid}").status_code == 204
    assert logged_in.get("/api/ai/conversations").json() == []


def test_status_lists_agents(logged_in):
    s = logged_in.get("/api/ai/status").json()
    assert s["connected"] is False and len(s["agents"]) == 12


def test_tutor_agent_row_is_added_to_an_older_database():
    """The live database was made before the Tutor existed; migration 0010 must add its row,
    or saving a Tutor answer fails with a foreign key error."""
    import os
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from app.core.db import engine

    with engine.begin() as c:
        c.execute(text("DELETE FROM ai_agents WHERE code = 'tutor'"))
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    command.downgrade(cfg, "0009")
    command.upgrade(cfg, "head")
    with engine.connect() as c:
        assert c.execute(text("SELECT name FROM ai_agents WHERE code = 'tutor'")).scalar() == "MarketMind Tutor"


def _stream_events(resp):
    return [json.loads(line) for line in resp.text.splitlines() if line.strip()]


def test_chat_stream_sends_words_as_they_come_then_the_saved_answer(logged_in):
    from app.ai.providers import GeminiProvider

    def handler(req):
        body = json.loads(req.content)
        assert body["stream"] is True
        assert body["model"] == "gemini-3.5-flash-lite"  # a lesson goes to the quicker model first
        sse = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': p}}]})}\n\n" for p in ["A pip ", "is a tiny ", "price step."])
        return httpx.Response(200, text=sse + "data: [DONE]\n\n")

    app.dependency_overrides[get_provider] = lambda: GeminiProvider("k", "gemini-3.8-flash", 10, httpx.MockTransport(handler))
    r = logged_in.post("/api/ai/chat/stream", json={"message": "What is a pip? I'm new"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    ev = _stream_events(r)
    assert ev[0] == {"type": "agent", "agent_code": "tutor", "agent_name": "MarketMind Tutor"}
    assert [e["delta"] for e in ev if e["type"] == "text"] == ["A pip ", "is a tiny ", "price step."]
    done = ev[-1]
    assert done["type"] == "done" and done["reply"]["content"] == "A pip is a tiny price step."
    assert done["reply"]["agent_name"] == "MarketMind Tutor"
    # it is saved like a normal answer, and the follow-up stays in the same conversation
    conv = logged_in.get(f"/api/ai/conversations/{done['conversation']['id']}").json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    r2 = logged_in.post("/api/ai/chat/stream", json={"message": "and a lot?", "conversation_id": done["conversation"]["id"]})
    assert _stream_events(r2)[-1]["conversation"]["id"] == done["conversation"]["id"]


def test_chat_stream_failure_gives_a_clear_message_and_keeps_the_question(logged_in):
    provider = AnthropicProvider("test-key", "claude-test", 10, httpx.MockTransport(lambda r: httpx.Response(500)))
    app.dependency_overrides[get_provider] = lambda: provider
    ev = _stream_events(logged_in.post("/api/ai/chat/stream", json={"message": "hello"}))
    assert ev[-1]["type"] == "error" and "saved" in ev[-1]["message"]
    with engine.connect() as c:
        assert c.execute(text("select count(*) from ai_messages where role='user'")).scalar() == 1


def test_chat_stream_works_for_providers_that_cannot_stream_and_checks_ownership(client):
    register(client)
    ev = _stream_events(client.post("/api/ai/chat/stream", json={"message": "hello"}))
    assert ev[-1]["type"] == "done" and ev[-1]["reply"]["is_setup_mode"] is True  # no AI key: the setup reply still arrives
    conv_id = ev[-1]["conversation"]["id"]
    client.cookies.clear()
    register(client, email="other@example.com")
    assert client.post("/api/ai/chat/stream", json={"message": "x", "conversation_id": conv_id}).status_code == 404
