from pathlib import Path

from backend.api.dependencies import service, settings
from backend.knowledge.service import KnowledgeService


FIXTURES = [
    ("payment_redis_pool_incident.md", "payment", "incident", ["redis", "connection-pool"]),
    ("payment_redis_runbook.md", "payment", "runbook", ["redis", "troubleshooting"]),
    ("prompt_injection_security_test.md", "payment", "security-test", ["redis", "security-test"]),
]


def main() -> None:
    tenant = settings.knowledge_service_tenant_id or "local-demo"
    knowledge = KnowledgeService(service.db)
    space = next((x for x in service.db.list_knowledge_spaces(tenant) if x["slug"] == "devflow-engineering"), None)
    if not space:
        space = knowledge.create_space(tenant, name="DevFlow Engineering", type="engineering", description="Sanitized runbooks, API guidance and onboarding knowledge for service integration tests.", visibility="restricted", owner_user_id=tenant)
    for group in ("developer", "engineering", "support", "product"):
        service.db.set_space_permission(space["id"], tenant, "role", group, "viewer", tenant)
    root = Path(__file__).with_name("fixtures")
    try:
        for filename, service_name, doc_type, tags in FIXTURES:
            doc, duplicate = service.ingest(filename, (root / filename).read_bytes(), tenant, {"space_id": space["id"], "document_version": "demo-v1", "author": "Knowledge Platform Team", "source_updated_at": "2026-08-13", "tags": tags, "service_name": service_name, "document_type": doc_type, "access_level": "tenant"})
            print(f"{'existing' if duplicate else 'created'}: {doc['id']} {filename}")
    finally:
        service.close()


if __name__ == "__main__":
    main()
