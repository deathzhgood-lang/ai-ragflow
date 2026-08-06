from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.api.audit import write_audit
from backend.api.dependencies import admin, editor, knowledge, viewer
from backend.core.auth import Principal
from backend.core.schemas import (
    DocumentSummary,
    KnowledgeSpaceCreate,
    KnowledgeSpacePermissionCreate,
    KnowledgeSpacePermissionView,
    KnowledgeSpaceSummary,
    KnowledgeSpaceUpdate,
)


router = APIRouter(prefix="/api/knowledge-spaces", tags=["Knowledge Spaces"])


@router.get("", response_model=list[KnowledgeSpaceSummary])
def list_spaces(principal: Principal = Depends(viewer)) -> list[KnowledgeSpaceSummary]:
    return [
        KnowledgeSpaceSummary(**item)
        for item in knowledge.list_spaces(
            principal.tenant_id, principal.user_id, principal.role
        )
    ]


@router.post("", response_model=KnowledgeSpaceSummary, status_code=201)
def create_space(
    payload: KnowledgeSpaceCreate,
    request: Request,
    principal: Principal = Depends(editor),
) -> KnowledgeSpaceSummary:
    try:
        space = knowledge.create_space(
            principal.tenant_id,
            owner_user_id=principal.user_id,
            **payload.model_dump(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    write_audit(request, principal, "knowledge_space.create", space["id"], name=space["name"])
    return KnowledgeSpaceSummary(**space)


@router.get("/{space_id}", response_model=KnowledgeSpaceSummary)
def get_space(space_id: str, principal: Principal = Depends(viewer)) -> KnowledgeSpaceSummary:
    try:
        return KnowledgeSpaceSummary(
            **knowledge.get_space(
                principal.tenant_id, space_id, principal.user_id, principal.role
            )
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=404, detail="知识域不存在或不可访问。") from exc


@router.patch("/{space_id}", response_model=KnowledgeSpaceSummary)
def update_space(
    space_id: str,
    payload: KnowledgeSpaceUpdate,
    request: Request,
    principal: Principal = Depends(editor),
) -> KnowledgeSpaceSummary:
    try:
        space = knowledge.update_space(
            principal.tenant_id,
            space_id,
            payload.model_dump(exclude_none=True),
            principal.user_id,
            principal.role,
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=404, detail="知识域不存在或不可访问。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    write_audit(request, principal, "knowledge_space.update", space_id)
    return KnowledgeSpaceSummary(**space)


@router.delete("/{space_id}")
def archive_space(
    space_id: str,
    request: Request,
    principal: Principal = Depends(admin),
) -> dict[str, bool]:
    try:
        archived = knowledge.archive_space(
            principal.tenant_id, space_id, principal.user_id, principal.role
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=404, detail="知识域不存在或不可访问。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    write_audit(request, principal, "knowledge_space.archive", space_id)
    return {"archived": archived}


@router.get("/{space_id}/documents", response_model=list[DocumentSummary])
def list_space_documents(
    space_id: str,
    principal: Principal = Depends(viewer),
) -> list[DocumentSummary]:
    try:
        knowledge.get_space(
            principal.tenant_id, space_id, principal.user_id, principal.role
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=404, detail="知识域不存在或不可访问。") from exc
    return [
        DocumentSummary(**item)
        for item in knowledge.db.list_documents(owner_id=principal.tenant_id, space_id=space_id)
    ]


@router.get(
    "/{space_id}/permissions",
    response_model=list[KnowledgeSpacePermissionView],
)
def list_permissions(
    space_id: str,
    principal: Principal = Depends(editor),
) -> list[KnowledgeSpacePermissionView]:
    try:
        items = knowledge.list_permissions(
            principal.tenant_id, space_id, principal.user_id, principal.role
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=404, detail="知识域不存在或不可管理。") from exc
    return [KnowledgeSpacePermissionView(**item) for item in items]


@router.post(
    "/{space_id}/permissions",
    response_model=KnowledgeSpacePermissionView,
    status_code=201,
)
def grant_permission(
    space_id: str,
    payload: KnowledgeSpacePermissionCreate,
    request: Request,
    principal: Principal = Depends(editor),
) -> KnowledgeSpacePermissionView:
    try:
        permission = knowledge.grant_permission(
            principal.tenant_id,
            space_id,
            principal.user_id,
            principal.role,
            **payload.model_dump(),
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=404, detail="知识域不存在或不可管理。") from exc
    write_audit(
        request,
        principal,
        "knowledge_space.permission.grant",
        space_id,
        subject_type=payload.subject_type,
        subject_id=payload.subject_id,
        permission=payload.permission,
    )
    return KnowledgeSpacePermissionView(**permission)


@router.delete("/{space_id}/permissions")
def revoke_permission(
    space_id: str,
    request: Request,
    subject_type: str = Query(pattern="^(user|role)$"),
    subject_id: str = Query(min_length=1, max_length=120),
    principal: Principal = Depends(editor),
) -> dict[str, bool]:
    try:
        revoked = knowledge.revoke_permission(
            principal.tenant_id,
            space_id,
            principal.user_id,
            principal.role,
            subject_type,
            subject_id,
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=404, detail="知识域不存在或不可管理。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    write_audit(
        request,
        principal,
        "knowledge_space.permission.revoke",
        space_id,
        subject_type=subject_type,
        subject_id=subject_id,
    )
    return {"revoked": revoked}
