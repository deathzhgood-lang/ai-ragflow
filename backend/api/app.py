from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.dependencies import jobs, logger, metrics, service
from backend.api.routers import (
    chat,
    conversations,
    documents,
    evaluation,
    health,
    authentication,
    knowledge_spaces,
    monitoring,
    operations,
    users,
)
from backend.observability.runtime import install_observability
from backend.service_api.errors import install_service_api_errors
from backend.service_api.router import router as service_api_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    jobs.shutdown()
    service.close()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Enterprise Knowledge Copilot API",
        version="3.1.0",
        description=(
            "Enterprise knowledge spaces with OCR, structured document parsing, "
            "hybrid RAG retrieval, auditable citations and local LLM generation."
        ),
        openapi_tags=[
            {"name": "Knowledge Spaces", "description": "企业知识域、文档边界与检索范围管理。"},
            {"name": "Health", "description": "服务和模型依赖状态。"},
            {"name": "Documents", "description": "文档上传、更新、删除及切块查看。"},
            {"name": "Chat", "description": "知识问答和检索实验接口。"},
            {"name": "Users", "description": "当前用户身份。"},
            {"name": "Authentication", "description": "登录、会话、邀请和企业成员管理。"},
            {"name": "Conversations", "description": "会话和历史消息管理。"},
            {"name": "Operations", "description": "索引、后台任务和模型运维。"},
            {"name": "Evaluation", "description": "评测数据集和评测执行。"},
            {"name": "Monitoring", "description": "运行指标和审计日志。"},
            {"name": "Service Retrieval API", "description": "Stable tenant-safe HTTP API for external agents."},
        ],
        lifespan=lifespan,
    )
    allowed_origins = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            (
                "http://localhost:3000,http://127.0.0.1:3000,"
                "http://localhost:3001,http://127.0.0.1:3001,"
                "http://localhost:5173,http://127.0.0.1:5173"
            ),
        ).split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_observability(app, metrics, logger)
    app.state.service_api_logger = logger
    install_service_api_errors(app)

    app.include_router(health.router)
    app.include_router(authentication.router)
    app.include_router(users.router)
    app.include_router(conversations.router)
    app.include_router(knowledge_spaces.router)
    app.include_router(documents.router)
    app.include_router(chat.router)
    app.include_router(operations.router)
    app.include_router(evaluation.router)
    app.include_router(monitoring.router)
    app.include_router(service_api_router)

    return app


app = create_app()
