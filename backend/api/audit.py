import json
from datetime import datetime, timezone

from fastapi import Request

from backend.core.auth import Principal
from .dependencies import service


def write_audit(
    request: Request,
    principal: Principal,
    action: str,
    resource: str,
    outcome: str = "success",
    **detail,
) -> None:
    service.db.add_audit_log(
        {
            "request_id": getattr(request.state, "request_id", None),
            "actor_id": principal.user_id,
            "tenant_id": principal.tenant_id,
            "actor": principal.name,
            "role": principal.role,
            "action": action,
            "resource": resource,
            "outcome": outcome,
            "detail_json": json.dumps(detail, ensure_ascii=False),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
