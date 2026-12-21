from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.agent.conversation import (
    create_conversation,
    get_user_conversation,
    list_user_conversations,
)
from app.agent.orchestrator import run_genie_turn_stream
from app.agent.schemas import (
    ChatStreamRequest,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    CreateConversationRequest,
)
from app.api.deps import extract_bearer_token, get_current_user
from app.core.database import get_db
from app.models.user import User
from app.services.cart_service import serialize_cart
from app.services.order_service import list_orders

router = APIRouter(prefix="/api/agent", tags=["genie agent"])


@router.post(
    "/conversations",
    response_model=ConversationSummaryResponse,
    status_code=status.HTTP_201_CREATED,
)
def new_conversation(
    payload: CreateConversationRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationSummaryResponse:
    title = payload.title if payload is not None else "New Order Chat"
    conv = create_conversation(db, current_user, title=title)
    return ConversationSummaryResponse.model_validate(conv)


@router.get("/conversations", response_model=List[ConversationSummaryResponse])
def get_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ConversationSummaryResponse]:
    convs = list_user_conversations(db, current_user)
    return [ConversationSummaryResponse.model_validate(c) for c in convs]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation_detail(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    conv = get_user_conversation(db, current_user, conversation_id)
    return ConversationDetailResponse.model_validate(conv)


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatStreamRequest,
    bearer_token: str = Depends(extract_bearer_token),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    conv = get_user_conversation(db, current_user, payload.conversation_id)
    stream = run_genie_turn_stream(
        db=db,
        user=current_user,
        conversation=conv,
        user_message=payload.message,
        bearer_token=bearer_token,
        high_value_acknowledged=payload.high_value_acknowledged,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/cart")
def get_agent_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return serialize_cart(db, current_user)


@router.get("/orders")
def get_agent_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    return list_orders(db, current_user)
