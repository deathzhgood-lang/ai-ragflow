from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse

from backend.api.dependencies import admin, metrics, service
from backend.core.auth import Principal


router = APIRouter(tags=["Monitoring"])


@router.get("/api/metrics")
def metrics_json(_principal: Principal = Depends(admin)) -> dict:
    return {**metrics.snapshot(), **service.db.statistics()}


@router.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics(_principal: Principal = Depends(admin)) -> str:
    return metrics.prometheus(service.db.statistics())


@router.get("/api/audit-logs")
def audit_logs(
    limit: int = 100,
    principal: Principal = Depends(admin),
) -> list[dict]:
    return service.db.list_audit_logs(limit, principal.tenant_id)
