import time

from fastapi import APIRouter, Depends, HTTPException

from backend.api.dependencies import router_agent, service, settings, viewer
from backend.api.views import plan_view, router_view, source_view
from backend.core.auth import Principal
from backend.core.schemas import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    SearchRequest,
    SearchResponse,
)


router = APIRouter(tags=["Chat"])


@router.post("/api/search", response_model=SearchResponse)
def debug_search(
    request: SearchRequest,
    principal: Principal = Depends(viewer),
) -> SearchResponse:
    started = time.perf_counter()
    hits, plan = service.search_with_plan(
        request.query,
        request.top_k,
        request.document_ids,
        owner_id=principal.user_id,
    )
    return SearchResponse(
        query=request.query,
        plan=plan_view(plan),
        results=[source_view(hit) for hit in hits],
        elapsed_ms=round((time.perf_counter() - started) * 1000),
    )


@router.post(
    "/api/chat",
    response_model=ChatResponse,
    summary="知识库问答",
    description="执行查询路由、混合检索、重排和基于证据的回答生成。",
)
def chat(
    request: ChatRequest,
    principal: Principal = Depends(viewer),
) -> ChatResponse:
    started = time.perf_counter()
    if request.conversation_id:
        conversation = service.db.get_conversation(
            request.conversation_id,
            principal.user_id,
        )
        if not conversation:
            raise HTTPException(status_code=404, detail="会话不存在。")
    else:
        conversation = service.db.create_conversation(
            principal.user_id,
            request.question.strip()[:60],
        )
        for message in request.history[-6:]:
            service.db.add_message(
                conversation["id"],
                principal.user_id,
                message.role,
                message.content,
            )

    stored_messages = service.db.list_messages(
        conversation["id"],
        principal.user_id,
        limit=20,
    )
    history = [
        ChatMessage(role=message["role"], content=message["content"])
        for message in stored_messages[-6:]
    ]
    try:
        result = router_agent.execute(
            request.question,
            history,
            request.top_k,
            request.document_ids,
            principal.user_id,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    sources = [source_view(hit) for hit in result.hits]
    router = router_view(result.router)
    service.db.add_message(
        conversation["id"],
        principal.user_id,
        "user",
        request.question,
    )
    service.db.add_message(
        conversation["id"],
        principal.user_id,
        "assistant",
        result.answer,
        sources=[source.model_dump() for source in sources],
        grounded=result.grounded,
        mode=result.mode,
        router=router.model_dump(),
        elapsed_ms=elapsed_ms,
    )
    return ChatResponse(
        conversation_id=conversation["id"],
        answer=result.answer,
        sources=sources,
        grounded=result.grounded,
        mode=result.mode,
        model=(
            settings.llm_model
            if result.mode == "api"
            else "extractive-demo"
        ),
        plan=plan_view(result.plan),
        router=router,
        elapsed_ms=elapsed_ms,
    )
