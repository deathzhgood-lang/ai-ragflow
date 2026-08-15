"""Shared application runtime dependencies.

The objects remain process-wide to preserve the current runtime behavior. The
module boundary makes their ownership explicit and prepares later dependency
injection without changing business logic in this refactor.
"""

from backend.core.auth import AuthManager
from backend.auth import AuthenticationService
from backend.agent.workflow import RouterAgent
from backend.core.config import get_settings
from backend.observability.runtime import MetricsCollector, configure_logging
from backend.rag.pipeline import RAGService
from backend.knowledge.service import KnowledgeService
from backend.workers.index_manager import BackgroundIndexManager


settings = get_settings()
service = RAGService(settings)
knowledge = KnowledgeService(service.db)
router_agent = RouterAgent(service)
auth_service = AuthenticationService(service.db, settings)
auth = AuthManager(settings, service.db.ensure_user, auth_service.resolve_session)
jobs = BackgroundIndexManager(service.db, settings.background_workers)
metrics = MetricsCollector(settings.metrics_enabled)
logger = configure_logging(settings.log_dir, settings.knowledge_log_level)

viewer = auth.require("viewer")
editor = auth.require("editor")
admin = auth.require("admin")
