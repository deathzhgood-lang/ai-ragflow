from fastapi import APIRouter, Depends, HTTPException, Request

from backend.api.audit import write_audit
from backend.api.dependencies import service, viewer
from backend.core.auth import Principal
from backend.core.schemas import (
    ConversationCreate,
    ConversationDetail,
    ConversationSummary,
    ConversationUpdate,
)


router = APIRouter(tags=["Conversations"])


def _summary(item: dict) -> ConversationSummary:
    return ConversationSummary(**item)


def _detail(conversation: dict, messages: list[dict]) -> ConversationDetail:
    return ConversationDetail(**conversation, messages=messages)


@router.get("/api/conversations", response_model=list[ConversationSummary])
def list_conversations(
    limit: int = 50,
    principal: Principal = Depends(viewer),
) -> list[ConversationSummary]:
    return [
        _summary(item)
        for item in service.db.list_conversations(principal.user_id, limit)
    ]


@router.post(
    "/api/conversations",
    response_model=ConversationSummary,
    status_code=201,
)
def create_conversation(
    payload: ConversationCreate,
    request: Request,
    principal: Principal = Depends(viewer),
) -> ConversationSummary:
    conversation = service.db.create_conversation(
        principal.user_id,
        payload.title,
    )
    write_audit(
        request,
        principal,
        "conversation.create",
        conversation["id"],
    )
    return _summary(conversation)


@router.get(
    "/api/conversations/{conversation_id}",
    response_model=ConversationDetail,
)
def get_conversation(
    conversation_id: str,
    principal: Principal = Depends(viewer),
) -> ConversationDetail:
    conversation = service.db.get_conversation(
        conversation_id,
        principal.user_id,
    )
    if not conversation:
        raise HTTPException(status_code=404, detail="会话不存在。")
    messages = service.db.list_messages(
        conversation_id,
        principal.user_id,
    )
    return _detail(conversation, messages)


@router.patch(
    "/api/conversations/{conversation_id}",
    response_model=ConversationSummary,
)
def rename_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    request: Request,
    principal: Principal = Depends(viewer),
) -> ConversationSummary:
    if not service.db.rename_conversation(
        conversation_id,
        principal.user_id,
        payload.title,
    ):
        raise HTTPException(status_code=404, detail="会话不存在。")
    write_audit(
        request,
        principal,
        "conversation.rename",
        conversation_id,
    )
    conversation = service.db.get_conversation(
        conversation_id,
        principal.user_id,
    )
    return _summary(conversation)


@router.delete("/api/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    request: Request,
    principal: Principal = Depends(viewer),
) -> dict[str, bool]:
    if not service.db.delete_conversation(
        conversation_id,
        principal.user_id,
    ):
        raise HTTPException(status_code=404, detail="会话不存在。")
    write_audit(
        request,
        principal,
        "conversation.delete",
        conversation_id,
    )
    return {"deleted": True}
