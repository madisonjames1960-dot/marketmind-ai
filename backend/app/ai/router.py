import json
import queue
import threading
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.agents import AGENTS, AGENTS_BY_CODE
from app.ai.orchestrator import CURRENT_PHASE, answer
from app.ai.tools import TOOLS
from app.ai.providers import Provider, ProviderError, build_provider
from app.auth.deps import client_ip, get_current_user
from app.core.config import get_settings
from app.core.db import SessionLocal, get_db
from app.core.logging import log
from app.models import AIConversation, AIMessage, User
from app.core.platform import check_limit

router = APIRouter(prefix="/ai", tags=["ai"])


def get_provider() -> Provider | None:
    return build_provider(get_settings())


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    agent_code: str | None
    agent_name: str | None
    is_setup_mode: bool
    tool_calls: list[dict] = []
    created_at: str


class ConversationOut(BaseModel):
    id: str
    title: str
    updated_at: str


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class SendIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None


class SendOut(BaseModel):
    conversation: ConversationOut
    reply: MessageOut


def _msg(m: AIMessage) -> MessageOut:
    agent = AGENTS_BY_CODE.get(m.agent_code or "")
    return MessageOut(id=str(m.id), role=m.role, content=m.content, agent_code=m.agent_code,
                      agent_name=agent["name"] if agent else None, is_setup_mode=m.is_setup_mode,
                      tool_calls=m.tool_calls or [], created_at=m.created_at.isoformat())


def _conv(c: AIConversation) -> ConversationOut:
    return ConversationOut(id=str(c.id), title=c.title, updated_at=c.updated_at.isoformat())


def _own_conversation(db: Session, user: User, conversation_id: str) -> AIConversation:
    try:
        cid = uuid.UUID(conversation_id)
    except ValueError:
        raise HTTPException(404, "Conversation not found.")
    c = db.scalar(select(AIConversation).where(AIConversation.id == cid, AIConversation.user_id == user.id))
    if not c:
        raise HTTPException(404, "Conversation not found.")
    return c


@router.get("/status")
def ai_status(user: User = Depends(get_current_user), provider: Provider | None = Depends(get_provider)):
    return {
        "connected": provider is not None,
        "provider": provider.name if provider else None,
        "model": provider.model if provider else None,
        "current_phase": CURRENT_PHASE,
        "agents": [{**a, "live": a["live_phase"] <= CURRENT_PHASE} for a in AGENTS],
        "tools": [{"name": t.name, "description": t.description, "permission": t.permission} for t in TOOLS],
    }


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(AIConversation).where(AIConversation.user_id == user.id).order_by(AIConversation.updated_at.desc()).limit(100))
    return [_conv(c) for c in rows]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = _own_conversation(db, user, conversation_id)
    return ConversationDetail(**_conv(c).model_dump(), messages=[_msg(m) for m in c.messages])


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = _own_conversation(db, user, conversation_id)
    db.delete(c)
    db.commit()
    response.status_code = 204
    return response


@router.post("/chat", response_model=SendOut)
def send(body: SendIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db),
         provider: Provider | None = Depends(get_provider)):
    check_limit(db, user, "ai")
    text = body.message.strip()
    if not text:
        raise HTTPException(422, "Please type a message.")
    if body.conversation_id:
        conv = _own_conversation(db, user, body.conversation_id)
    else:
        conv = AIConversation(user_id=user.id)
        db.add(conv)
        db.flush()
    try:
        reply = answer(db, user, conv, text, provider, client_ip(request))
    except ProviderError:
        raise HTTPException(502, "The AI service did not respond properly. Your message was saved — please try again in a moment.")
    return SendOut(conversation=_conv(conv), reply=_msg(reply))


STREAM_PING_S = 10  # a small "still working" line while the model thinks, so connections don't go idle


@router.post("/chat/stream")
def send_stream(body: SendIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                provider: Provider | None = Depends(get_provider)):
    check_limit(db, user, "ai")
    """Same as /chat, but the answer arrives as it is written: one JSON object per line —
    agent, tool, text (a piece of the answer), ping, then done (the saved answer) or error."""
    text = body.message.strip()
    if not text:
        raise HTTPException(422, "Please type a message.")
    conv_id = _own_conversation(db, user, body.conversation_id).id if body.conversation_id else None
    user_id, ip = user.id, client_ip(request)
    events: queue.Queue = queue.Queue()

    def work() -> None:
        with SessionLocal() as s:
            try:
                u = s.get(User, user_id)
                if conv_id:
                    conv = s.get(AIConversation, conv_id)
                else:
                    conv = AIConversation(user_id=user_id)
                    s.add(conv)
                    s.flush()
                reply = answer(s, u, conv, text, provider, ip, on_event=events.put)
                events.put({"type": "done", "conversation": _conv(conv).model_dump(), "reply": _msg(reply).model_dump()})
            except ProviderError:
                events.put({"type": "error", "message": "The AI service did not respond properly. Your message was saved — please try again in a moment."})
            except Exception:
                log.exception("chat stream failed", extra={"extra_fields": {"path": "/api/ai/chat/stream"}})
                s.rollback()
                events.put({"type": "error", "message": "Something went wrong on our side. Please try again."})
            finally:
                events.put(None)

    threading.Thread(target=work, daemon=True).start()

    def lines():
        while True:
            try:
                ev = events.get(timeout=STREAM_PING_S)
            except queue.Empty:
                yield '{"type":"ping"}\n'
                continue
            if ev is None:
                return
            yield json.dumps(ev, default=str) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
