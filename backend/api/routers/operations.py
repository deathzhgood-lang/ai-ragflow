from fastapi import APIRouter, Depends, HTTPException, Request

from backend.api.audit import write_audit
from backend.api.dependencies import admin, editor, jobs, service
from backend.api.views import document_view
from backend.core.auth import Principal
from backend.core.config import PROJECT_ROOT
from backend.core.schemas import DocumentSummary, IndexJobView


router = APIRouter(tags=["Operations"])


@router.post("/api/index/rebuild")
def rebuild_index(
    request: Request,
    principal: Principal = Depends(admin),
) -> dict[str, int]:
    result = service.reindex_all(principal.tenant_id)
    write_audit(request, principal, "index.rebuild", "knowledge-base", **result)
    return result


@router.post("/api/index/rebuild/background", response_model=IndexJobView, status_code=202)
def rebuild_index_background(
    request: Request,
    principal: Principal = Depends(editor),
) -> IndexJobView:
    job = jobs.submit(
        "rebuild",
        None,
        None,
        lambda: service.reindex_all(principal.tenant_id),
        owner_id=principal.tenant_id,
    )
    write_audit(request, principal, "index.rebuild.enqueue", job["id"])
    return IndexJobView(**job)


@router.post("/api/models/warmup")
def warmup_models(
    request: Request,
    principal: Principal = Depends(admin),
) -> dict[str, object]:
    result = service.warmup_models()
    write_audit(request, principal, "models.warmup", "local-models")
    return result


@router.get("/api/jobs", response_model=list[IndexJobView])
def list_jobs(
    limit: int = 50,
    principal: Principal = Depends(editor),
) -> list[IndexJobView]:
    return [
        IndexJobView(**job)
        for job in service.db.list_jobs(limit, principal.tenant_id)
    ]


@router.get("/api/jobs/{job_id}", response_model=IndexJobView)
def get_job(
    job_id: str,
    principal: Principal = Depends(editor),
) -> IndexJobView:
    job = service.db.get_job(job_id, principal.tenant_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在。")
    return IndexJobView(**job)


@router.post("/api/demo/load", response_model=DocumentSummary)
def load_demo_document(
    request: Request,
    principal: Principal = Depends(editor),
) -> DocumentSummary:
    sample = PROJECT_ROOT / "sample_docs" / "星海科技员工手册.md"
    document, duplicate = service.ingest(
        sample.name,
        sample.read_bytes(),
        principal.tenant_id,
    )
    write_audit(request, principal, "demo.load", document["id"], duplicate=duplicate)
    return document_view(document)
