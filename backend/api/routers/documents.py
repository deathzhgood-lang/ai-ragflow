from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from backend.api.audit import write_audit
from backend.api.dependencies import admin, editor, service, viewer
from backend.api.views import document_view
from backend.core.auth import Principal
from backend.core.schemas import ChunkView, DocumentSummary, IndexJobView


router = APIRouter(tags=["Documents"])


@router.get("/api/documents", response_model=list[DocumentSummary])
def list_documents(principal: Principal = Depends(viewer)) -> list[DocumentSummary]:
    return [
        document_view(document)
        for document in service.list_documents(principal.user_id)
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
    principal: Principal = Depends(editor),
) -> DocumentSummary:
    try:
        data = await file.read()
        document, duplicate = service.ingest(
            file.filename or "document.txt",
            data,
            principal.user_id,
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
    principal: Principal = Depends(editor),
) -> IndexJobView:
    from backend.api.dependencies import jobs

    data = await file.read()
    filename = file.filename or "document.txt"

    def work() -> dict:
        document, duplicate = service.ingest(
            filename,
            data,
            principal.user_id,
        )
        return {**document, "duplicate": duplicate}

    job = jobs.submit(
        "ingest",
        filename,
        None,
        work,
        owner_id=principal.user_id,
    )
    write_audit(request, principal, "document.upload.enqueue", job["id"], filename=filename)
    return IndexJobView(**job)


@router.put("/api/documents/{document_id}", response_model=DocumentSummary)
async def update_document(
    document_id: str,
    request: Request,
    file: UploadFile = File(...),
    principal: Principal = Depends(editor),
) -> DocumentSummary:
    try:
        document, unchanged = service.update(
            document_id,
            file.filename or "document.txt",
            await file.read(),
            principal.user_id,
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
    principal: Principal = Depends(editor),
) -> IndexJobView:
    from backend.api.dependencies import jobs

    if not service.db.get_document(document_id, principal.user_id):
        raise HTTPException(status_code=404, detail="文档不存在。")
    data = await file.read()
    filename = file.filename or "document.txt"

    def work() -> dict:
        document, unchanged = service.update(
            document_id,
            filename,
            data,
            principal.user_id,
        )
        return {**document, "unchanged": unchanged}

    job = jobs.submit(
        "update",
        filename,
        document_id,
        work,
        owner_id=principal.user_id,
    )
    write_audit(request, principal, "document.update.enqueue", job["id"], document_id=document_id)
    return IndexJobView(**job)


@router.delete("/api/documents/{document_id}")
def delete_document(
    document_id: str,
    request: Request,
    principal: Principal = Depends(admin),
) -> dict[str, bool]:
    if not service.delete(document_id, principal.user_id):
        raise HTTPException(status_code=404, detail="文档不存在。")
    write_audit(request, principal, "document.delete", document_id)
    return {"deleted": True}


@router.get("/api/documents/{document_id}/chunks", response_model=list[ChunkView])
def list_chunks(
    document_id: str,
    principal: Principal = Depends(viewer),
) -> list[ChunkView]:
    if not service.db.get_document(document_id, principal.user_id):
        raise HTTPException(status_code=404, detail="文档不存在。")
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
        for chunk in service.db.list_chunks(document_id, principal.user_id)
    ]
