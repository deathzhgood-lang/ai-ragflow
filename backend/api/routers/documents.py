import json
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile

from backend.api.audit import write_audit
from backend.api.dependencies import admin, editor, knowledge, service, viewer
from backend.api.views import document_view
from backend.core.auth import Principal
from backend.core.schemas import ChunkView, DocumentSummary, IndexJobView


router = APIRouter(tags=["Documents"])


def _document_metadata(
    principal: Principal,
    space_id: str | None,
    document_version: str | None,
    author: str | None,
    source_updated_at: str | None,
    tags: str | None,
    lifecycle_status: str | None,
) -> dict:
    if space_id:
        try:
            knowledge.get_space(
                principal.tenant_id,
                space_id,
                principal.user_id,
                principal.role,
                minimum_permission="editor",
            )
        except (KeyError, PermissionError) as exc:
            raise HTTPException(status_code=404, detail="知识域不存在或不可访问。") from exc
    if lifecycle_status is not None and lifecycle_status not in {"active", "deprecated", "archived"}:
        raise HTTPException(status_code=400, detail="文档状态不合法。")
    parsed_tags: list[str] = []
    if tags:
        try:
            decoded = json.loads(tags)
            if isinstance(decoded, list):
                parsed_tags = [str(item).strip() for item in decoded if str(item).strip()]
            else:
                raise ValueError
        except (json.JSONDecodeError, ValueError):
            parsed_tags = [item.strip() for item in re.split(r"[,，\n]", tags) if item.strip()]
    metadata: dict = {}
    if space_id:
        metadata["space_id"] = space_id
    if document_version is not None:
        metadata["document_version"] = document_version.strip() or None
    if author is not None:
        metadata["author"] = author.strip() or None
    if source_updated_at is not None:
        metadata["source_updated_at"] = source_updated_at.strip() or None
    if tags is not None:
        metadata["tags"] = parsed_tags[:20]
    if lifecycle_status is not None:
        metadata["lifecycle_status"] = lifecycle_status
    return metadata


def _require_document_access(
    document_id: str,
    principal: Principal,
    minimum_permission: str = "viewer",
) -> dict:
    document = service.db.get_document(document_id, principal.tenant_id)
    if not document or not document.get("space_id"):
        raise HTTPException(status_code=404, detail="文档不存在或不可访问。")
    try:
        knowledge.get_space(
            principal.tenant_id,
            document["space_id"],
            principal.user_id,
            principal.role,
            minimum_permission=minimum_permission,
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=404, detail="文档不存在或不可访问。") from exc
    return document


@router.get("/api/documents", response_model=list[DocumentSummary])
def list_documents(
    space_id: str | None = Query(default=None),
    principal: Principal = Depends(viewer),
) -> list[DocumentSummary]:
    if space_id:
        try:
            knowledge.get_space(
                principal.tenant_id,
                space_id,
                principal.user_id,
                principal.role,
            )
        except (KeyError, PermissionError) as exc:
            raise HTTPException(status_code=404, detail="知识域不存在或不可访问。") from exc
    accessible_spaces = set(
        knowledge.select_space_ids(
            principal.tenant_id,
            principal.user_id,
            principal.role,
            [space_id] if space_id else None,
        )
    )
    return [
        document_view(document)
        for document in service.list_documents(principal.tenant_id, space_id)
        if document.get("space_id") in accessible_spaces
    ]


@router.post(
    "/api/documents",
    response_model=DocumentSummary,
    status_code=201,
    summary="上传并索引文档",
    description="接收PDF、DOCX、Markdown或TXT文件，完成解析、切块、向量化和持久化。",
)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    space_id: str | None = Form(default=None),
    document_version: str | None = Form(default=None),
    author: str | None = Form(default=None),
    source_updated_at: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    lifecycle_status: str | None = Form(default=None),
    principal: Principal = Depends(editor),
) -> DocumentSummary:
    try:
        data = await file.read()
        document, duplicate = service.ingest(
            file.filename or "document.txt",
            data,
            principal.tenant_id,
            _document_metadata(
                principal, space_id, document_version, author,
                source_updated_at, tags, lifecycle_status
            ),
        )
        write_audit(
            request,
            principal,
            "document.upload",
            document["id"],
            duplicate=duplicate,
            filename=document["name"],
        )
        return document_view(document)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"文档处理失败：{exc}") from exc


@router.post("/api/documents/background", response_model=IndexJobView, status_code=202)
async def upload_document_background(
    request: Request,
    file: UploadFile = File(...),
    space_id: str | None = Form(default=None),
    document_version: str | None = Form(default=None),
    author: str | None = Form(default=None),
    source_updated_at: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    lifecycle_status: str | None = Form(default=None),
    principal: Principal = Depends(editor),
) -> IndexJobView:
    from backend.api.dependencies import jobs

    data = await file.read()
    filename = file.filename or "document.txt"
    metadata = _document_metadata(
        principal, space_id, document_version, author,
        source_updated_at, tags, lifecycle_status
    )

    def work() -> dict:
        document, duplicate = service.ingest(
            filename,
            data,
            principal.tenant_id,
            metadata,
        )
        return {**document, "duplicate": duplicate}

    job = jobs.submit(
        "ingest",
        filename,
        None,
        work,
        owner_id=principal.tenant_id,
    )
    write_audit(request, principal, "document.upload.enqueue", job["id"], filename=filename)
    return IndexJobView(**job)


@router.put("/api/documents/{document_id}", response_model=DocumentSummary)
async def update_document(
    document_id: str,
    request: Request,
    file: UploadFile = File(...),
    space_id: str | None = Form(default=None),
    document_version: str | None = Form(default=None),
    author: str | None = Form(default=None),
    source_updated_at: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    lifecycle_status: str | None = Form(default=None),
    principal: Principal = Depends(editor),
) -> DocumentSummary:
    existing = _require_document_access(document_id, principal, "editor")
    target_space_id = space_id or existing.get("space_id")
    try:
        document, unchanged = service.update(
            document_id,
            file.filename or "document.txt",
            await file.read(),
            principal.tenant_id,
            _document_metadata(
                principal, target_space_id, document_version, author,
                source_updated_at, tags, lifecycle_status
            ),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    write_audit(
        request,
        principal,
        "document.update",
        document_id,
        unchanged=unchanged,
        filename=document["name"],
    )
    return document_view(document)


@router.put("/api/documents/{document_id}/background", response_model=IndexJobView, status_code=202)
async def update_document_background(
    document_id: str,
    request: Request,
    file: UploadFile = File(...),
    space_id: str | None = Form(default=None),
    document_version: str | None = Form(default=None),
    author: str | None = Form(default=None),
    source_updated_at: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    lifecycle_status: str | None = Form(default=None),
    principal: Principal = Depends(editor),
) -> IndexJobView:
    from backend.api.dependencies import jobs

    existing = _require_document_access(document_id, principal, "editor")
    data = await file.read()
    filename = file.filename or "document.txt"
    metadata = _document_metadata(
        principal, space_id or existing.get("space_id"), document_version, author,
        source_updated_at, tags, lifecycle_status
    )

    def work() -> dict:
        document, unchanged = service.update(
            document_id,
            filename,
            data,
            principal.tenant_id,
            metadata,
        )
        return {**document, "unchanged": unchanged}

    job = jobs.submit(
        "update",
        filename,
        document_id,
        work,
        owner_id=principal.tenant_id,
    )
    write_audit(request, principal, "document.update.enqueue", job["id"], document_id=document_id)
    return IndexJobView(**job)


@router.delete("/api/documents/{document_id}")
def delete_document(
    document_id: str,
    request: Request,
    principal: Principal = Depends(admin),
) -> dict[str, bool]:
    _require_document_access(document_id, principal, "admin")
    if not service.delete(document_id, principal.tenant_id):
        raise HTTPException(status_code=404, detail="文档不存在。")
    write_audit(request, principal, "document.delete", document_id)
    return {"deleted": True}


@router.get("/api/documents/{document_id}/chunks", response_model=list[ChunkView])
def list_chunks(
    document_id: str,
    principal: Principal = Depends(viewer),
) -> list[ChunkView]:
    _require_document_access(document_id, principal)
    return [
        ChunkView(
            id=chunk["id"],
            index=chunk["chunk_index"],
            heading=chunk["heading"],
            page_start=chunk["page_start"],
            page_end=chunk["page_end"],
            char_count=chunk["char_count"],
            content=chunk["content"],
        )
        for chunk in service.db.list_chunks(document_id, principal.tenant_id)
    ]
