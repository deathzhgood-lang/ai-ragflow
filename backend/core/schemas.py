from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class DocumentSummary(BaseModel):
    id: str
    space_id: str | None = None
    space_name: str | None = None
    name: str
    file_type: str
    size_bytes: int
    status: str
    page_count: int
    chunk_count: int
    embedding_profile: str
    warnings: list[str] = []
    document_version: str | None = None
    author: str | None = None
    source_updated_at: str | None = None
    tags: list[str] = []
    lifecycle_status: Literal["active", "deprecated", "archived"] = "active"
    created_at: str


class KnowledgeSpaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    type: Literal["engineering", "api", "product", "bug", "business", "general"] = "engineering"
    description: str = Field(default="", max_length=500)
    visibility: Literal["restricted", "public"] = "restricted"


class KnowledgeSpaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    type: Literal["engineering", "api", "product", "bug", "business", "general"] | None = None
    description: str | None = Field(default=None, max_length=500)
    visibility: Literal["restricted", "public"] | None = None


class KnowledgeSpaceSummary(BaseModel):
    id: str
    name: str
    slug: str
    type: str
    description: str
    visibility: str
    status: str
    permission: Literal["viewer", "editor", "admin"] = "viewer"
    owner_user_id: str
    document_count: int = 0
    chunk_count: int = 0
    last_document_at: str | None = None
    created_at: str
    updated_at: str


class KnowledgeSpacePermissionCreate(BaseModel):
    subject_type: Literal["user", "role"]
    subject_id: str = Field(min_length=1, max_length=120)
    permission: Literal["viewer", "editor", "admin"]


class KnowledgeSpacePermissionView(KnowledgeSpacePermissionCreate):
    space_id: str
    tenant_id: str
    created_by: str
    created_at: str


class ChunkView(BaseModel):
    id: str
    index: int
    heading: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    char_count: int
    content: str


class SourceView(BaseModel):
    chunk_id: str
    document_id: str
    document_name: str
    chunk_index: int
    heading: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    content: str
    score: float
    semantic_score: float
    keyword_score: float
    rerank_score: float | None = None
    space_id: str | None = None
    space_name: str | None = None
    document_version: str | None = None
    author: str | None = None
    source_updated_at: str | None = None
    lifecycle_status: str | None = None


class QueryPlanView(BaseModel):
    route: Literal["exact", "factual", "comparison", "multi_hop", "broad"]
    top_k: int
    candidate_limit: int
    use_query_rewrite: bool
    reason: str


class RouterDecisionView(BaseModel):
    intent: Literal["knowledge_query", "document_summary", "casual_chat"]
    confidence: float
    reason: str
    workflow: list[str]
    domain: Literal["api", "troubleshooting", "technical", "product", "general"] = "general"
    answer_template: Literal["technical", "troubleshooting", "process", "summary", "general"] = "general"
    recommended_space_types: list[str] = []


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    document_ids: list[str] | None = None
    space_ids: list[str] | None = None


class SearchResponse(BaseModel):
    query: str
    space_ids: list[str] = []
    plan: QueryPlanView
    results: list[SourceView]
    elapsed_ms: int


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[ChatMessage] = []
    top_k: int | None = Field(default=None, ge=2, le=20)
    document_ids: list[str] | None = None
    space_ids: list[str] | None = None
    conversation_id: str | None = None


class ChatResponse(BaseModel):
    conversation_id: str
    space_ids: list[str] = []
    answer: str
    sources: list[SourceView]
    grounded: bool
    mode: Literal["api", "extractive-demo"]
    model: str
    plan: QueryPlanView
    router: RouterDecisionView
    elapsed_ms: int


class UserView(BaseModel):
    id: str
    tenant_id: str
    email: str | None = None
    display_name: str
    role: Literal["viewer", "editor", "admin"]
    status: Literal["active", "disabled"] = "active"
    must_change_password: bool = False
    last_login_at: str | None = None
    created_at: str
    updated_at: str


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class AuthSessionView(BaseModel):
    user: UserView
    expires_at: str


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class InvitationCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    display_name: str = Field(min_length=1, max_length=80)
    role: Literal["viewer", "editor", "admin"] = "viewer"


class InvitationAccept(BaseModel):
    token: str = Field(min_length=20, max_length=256)
    password: str = Field(min_length=10, max_length=128)
    display_name: str | None = Field(default=None, max_length=80)


class InvitationView(BaseModel):
    id: str
    tenant_id: str
    email: str
    display_name: str
    role: Literal["viewer", "editor", "admin"]
    expires_at: str
    accepted_at: str | None = None
    created_by: str
    created_at: str


class InvitationCreated(InvitationView):
    token: str


class UserRoleUpdate(BaseModel):
    role: Literal["viewer", "editor", "admin"]


class UserStatusUpdate(BaseModel):
    status: Literal["active", "disabled"]


class ConversationCreate(BaseModel):
    title: str = Field(default="新对话", min_length=1, max_length=80)


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=80)


class ConversationSummary(BaseModel):
    id: str
    title: str
    message_count: int
    created_at: str
    updated_at: str


class ConversationMessageView(BaseModel):
    id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    sources: list[SourceView] = []
    grounded: bool | None = None
    mode: str | None = None
    router: RouterDecisionView | None = None
    elapsed_ms: int | None = None
    created_at: str


class ConversationDetail(ConversationSummary):
    messages: list[ConversationMessageView] = []


class IndexJobView(BaseModel):
    id: str
    kind: str
    status: Literal["queued", "running", "completed", "failed"]
    document_id: str | None = None
    filename: str | None = None
    progress: int
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None


class EvaluationRunRequest(BaseModel):
    limit: int | None = Field(default=None, ge=1, le=100)
    category: str | None = None
    generate_answers: bool = False


class HealthResponse(BaseModel):
    status: str
    llm_configured: bool
    llm_local: bool
    embedding_mode: Literal["api", "bge-m3", "hash"]
    llm_model: str
    embedding_model: str
    embedding_profile: str
    reranker_enabled: bool
    reranker_model: str | None = None
    query_rewrite_enabled: bool
    adaptive_top_k_enabled: bool
    retrieval_mode: str
    ocr_enabled: bool
    ocr_engine_available: bool
    table_extraction_enabled: bool
    auth_enabled: bool
