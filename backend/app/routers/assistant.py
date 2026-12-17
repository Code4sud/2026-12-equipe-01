"""Page 3 · Plain-French assistant, read-only, every figure checked."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from ..deps import ERR_400, ERR_401, ERR_404, CurrentUser, error_responses
from ..errors import not_implemented
from ..schemas.models import (
    Conversation,
    ConversationDetail,
    MessageRequest,
    MessageResponse,
    Suggestions,
)

router = APIRouter(tags=["Page 3 · Assistant"])

ConversationIdPath = Annotated[
    str, Path(alias="conversation_id", description="Identifiant de la conversation.")
]


@router.post(
    "/assistant/conversations",
    operation_id="createConversation",
    summary="Ouvrir une conversation",
    status_code=201,
    response_model=Conversation,
    responses=error_responses(ERR_401),
)
def create_conversation(user: CurrentUser) -> Conversation:
    raise not_implemented("createConversation")


@router.post(
    "/assistant/conversations/{conversation_id}/messages",
    operation_id="postMessage",
    summary="Poser une question à l'assistant",
    response_model=MessageResponse,
    responses=error_responses(ERR_400, ERR_401, ERR_404),
)
def post_message(
    user: CurrentUser, conversation_id: ConversationIdPath, body: MessageRequest
) -> MessageResponse:
    raise not_implemented("postMessage")


@router.get(
    "/assistant/conversations/{conversation_id}",
    operation_id="getConversation",
    summary="Historique d'une conversation",
    response_model=ConversationDetail,
    responses=error_responses(ERR_401, ERR_404),
)
def get_conversation(user: CurrentUser, conversation_id: ConversationIdPath) -> ConversationDetail:
    raise not_implemented("getConversation")


@router.get(
    "/assistant/suggestions",
    operation_id="listSuggestions",
    summary="Exemples de questions cliquables",
    response_model=Suggestions,
    responses=error_responses(ERR_401),
)
def list_suggestions(user: CurrentUser) -> Suggestions:
    raise not_implemented("listSuggestions")
