from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import NotFoundError
from app.models.conversation import Conversation, Message
from app.models.user import User


def create_conversation(db: Session, user: User, *, title: str = "New Order Chat") -> Conversation:
    conv = Conversation(
        user_id=user.id,
        title=(title or "New Order Chat").strip()[:160],
        context_json={},
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def list_user_conversations(db: Session, user: User, *, limit: int = 50) -> List[Conversation]:
    return list(
        db.scalars(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.updated_at.desc())
            .limit(max(1, min(limit, 100)))
        ).all()
    )


def get_user_conversation(db: Session, user: User, conversation_id: str) -> Conversation:
    conv = db.scalar(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(
            Conversation.id == conversation_id.strip(),
            Conversation.user_id == user.id,
        )
    )
    if conv is None:
        raise NotFoundError("Conversation not found.", code="CONVERSATION_NOT_FOUND")
    return conv


def append_message(
    db: Session,
    conversation: Conversation,
    *,
    role: str,
    content: str,
    tool_calls_json: Optional[List[Dict[str, Any]]] = None,
    latency_ms: Optional[int] = None,
    tokens_in: Optional[int] = None,
    tokens_out: Optional[int] = None,
    cost_usd: Optional[float] = None,
) -> Message:
    msg = Message(
        conversation_id=conversation.id,
        role=role,
        content=content,
        tool_calls_json=tool_calls_json,
        latency_ms=latency_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
    )
    db.add(msg)
    db.flush()
    return msg


def update_conversation_context(
    db: Session,
    conversation: Conversation,
    *,
    updates: Dict[str, Any],
    auto_title: Optional[str] = None,
) -> None:
    ctx = dict(conversation.context_json or {})
    ctx.update(updates)
    conversation.context_json = ctx
    if auto_title and conversation.title == "New Order Chat":
        cleaned = " ".join(auto_title.strip().split())
        if cleaned:
            conversation.title = cleaned[:72] + ("…" if len(cleaned) > 72 else "")
    db.add(conversation)
    db.flush()


def build_bounded_llm_history(
    conversation: Conversation,
    *,
    max_messages: int = 20,
) -> List[Dict[str, Any]]:
    """Build bounded chat history from persisted user/assistant turns."""
    recent = [
        m for m in conversation.messages if m.role in ("user", "assistant")
    ][-max(1, max_messages):]
    history: List[Dict[str, Any]] = []
    for msg in recent:
        history.append({"role": msg.role, "content": msg.content})
    return history
