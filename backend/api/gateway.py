"""Port-aware ASGI gateway for local administration and LAN retrieval."""

from fastapi import FastAPI

from backend.api.app import app as administration_app
from backend.api.dependencies import logger, metrics, settings
from backend.observability.runtime import install_observability
from backend.service_api.errors import install_service_api_errors
from backend.service_api.router import router as service_router


service_app = FastAPI(
    title="Enterprise Knowledge Copilot Service API",
    version="1.0.0",
    description="Tenant-safe retrieval boundary for trusted external agents.",
    openapi_tags=[{"name": "Service Retrieval API", "description": "Health and authenticated retrieval."}],
)
install_observability(service_app, metrics, logger)
service_app.state.service_api_logger = logger
install_service_api_errors(service_app)
service_app.include_router(service_router)


class PortAwareApplication:
    def __init__(self, local_app, integration_app, integration_port: int):
        self.local_app = local_app
        self.integration_app = integration_app
        self.integration_port = integration_port

    async def __call__(self, scope, receive, send):
        server = scope.get("server") or (None, None)
        target = self.integration_app if scope["type"] in {"http", "websocket"} and server[1] == self.integration_port else self.local_app
        await target(scope, receive, send)


app = PortAwareApplication(administration_app, service_app, settings.knowledge_api_port)

