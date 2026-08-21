from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from backend.api.audit import write_audit
from backend.api.dependencies import admin, auth_service, service, settings, viewer
from backend.auth import AuthenticationError, SessionResult
from backend.auth.cookies import secure_cookie
from backend.core.auth import Principal
from backend.core.schemas import (
    AuthSessionView,
    ChangePasswordRequest,
    InvitationAccept,
    InvitationCreate,
    InvitationCreated,
    InvitationView,
    LoginRequest,
    UserRoleUpdate,
    UserStatusUpdate,
    UserView,
)


router = APIRouter(tags=["Authentication"])


def _client_ip(request: Request) -> str:
    return (
        request.headers.get("CF-Connecting-IP")
        or request.headers.get("X-Forwarded-For", "").split(",", 1)[0].strip()
        or (request.client.host if request.client else "unknown")
    )


def _secure_cookie(request: Request) -> bool:
    return secure_cookie(request)


def _user_view(user: dict) -> UserView:
    data = {
        key: value
        for key, value in user.items()
        if key
        in {
            "id",
            "tenant_id",
            "email",
            "display_name",
            "role",
            "status",
            "must_change_password",
            "last_login_at",
            "created_at",
            "updated_at",
        }
    }
    data["must_change_password"] = bool(user.get("must_change_password", False))
    return UserView(**data)


def _set_session_cookie(response: Response, request: Request, result: SessionResult) -> None:
    expires_at = datetime.fromisoformat(result.expires_at)
    max_age = max(1, int((expires_at - datetime.now(expires_at.tzinfo)).total_seconds()))
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=result.token,
        max_age=max_age,
        httponly=True,
        secure=_secure_cookie(request),
        samesite="strict",
        path="/api",
    )


def _auth_error(exc: AuthenticationError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))


@router.post("/api/auth/login", response_model=AuthSessionView)
def login(payload: LoginRequest, request: Request, response: Response) -> AuthSessionView:
    try:
        result = auth_service.login(
            payload.email,
            payload.password,
            _client_ip(request),
            request.headers.get("User-Agent", ""),
        )
    except AuthenticationError as exc:
        raise _auth_error(exc) from exc
    _set_session_cookie(response, request, result)
    user = _user_view(result.user)
    write_audit(
        request,
        Principal(user_id=user.id, tenant_id=user.tenant_id, name=user.display_name, role=user.role),
        "auth.login",
        user.id,
    )
    return AuthSessionView(user=user, expires_at=result.expires_at)


@router.post("/api/auth/refresh", response_model=AuthSessionView)
def refresh_session(request: Request, response: Response) -> AuthSessionView:
    token = request.cookies.get(settings.auth_cookie_name, "")
    try:
        result = auth_service.refresh(token, _client_ip(request), request.headers.get("User-Agent", ""))
    except AuthenticationError as exc:
        response.delete_cookie(settings.auth_cookie_name, path="/api")
        raise _auth_error(exc) from exc
    _set_session_cookie(response, request, result)
    return AuthSessionView(user=_user_view(result.user), expires_at=result.expires_at)


@router.post("/api/auth/logout", status_code=204)
def logout(request: Request, response: Response) -> Response:
    auth_service.logout(request.cookies.get(settings.auth_cookie_name, ""))
    response.delete_cookie(settings.auth_cookie_name, path="/api")
    response.status_code = 204
    return response


@router.get("/api/auth/me", response_model=UserView)
def current_session(principal: Principal = Depends(viewer)) -> UserView:
    user = service.db.get_user_auth(principal.user_id) or service.db.get_user(principal.user_id)
    return _user_view(user)


@router.post("/api/auth/change-password", response_model=AuthSessionView)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    principal: Principal = Depends(viewer),
) -> AuthSessionView:
    try:
        auth_service.change_password(principal.user_id, payload.current_password, payload.new_password)
    except AuthenticationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    auth_service.db.revoke_user_sessions(principal.user_id)
    user = service.db.get_user_auth(principal.user_id)
    result = auth_service.create_session(user, _client_ip(request), request.headers.get("User-Agent", ""))
    _set_session_cookie(response, request, result)
    write_audit(request, principal, "auth.password.change", principal.user_id)
    return AuthSessionView(user=_user_view(user), expires_at=result.expires_at)


@router.post("/api/auth/accept-invitation", response_model=AuthSessionView)
def accept_invitation(payload: InvitationAccept, request: Request, response: Response) -> AuthSessionView:
    try:
        result = auth_service.accept_invitation(
            payload.token,
            payload.password,
            payload.display_name,
            _client_ip(request),
            request.headers.get("User-Agent", ""),
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _set_session_cookie(response, request, result)
    return AuthSessionView(user=_user_view(result.user), expires_at=result.expires_at)


@router.get("/api/admin/users", response_model=list[UserView])
def list_users(principal: Principal = Depends(admin)) -> list[UserView]:
    return [_user_view(user) for user in service.db.list_tenant_users(principal.tenant_id)]


@router.get("/api/admin/invitations", response_model=list[InvitationView])
def list_invitations(principal: Principal = Depends(admin)) -> list[InvitationView]:
    return [InvitationView(**item) for item in service.db.list_invitations(principal.tenant_id)]


@router.post("/api/admin/invitations", response_model=InvitationCreated, status_code=201)
def create_invitation(
    payload: InvitationCreate,
    request: Request,
    principal: Principal = Depends(admin),
) -> InvitationCreated:
    try:
        invitation, token = auth_service.create_invitation(
            principal.tenant_id,
            principal.user_id,
            payload.email,
            payload.display_name,
            payload.role,
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    write_audit(request, principal, "user.invite", invitation["id"], email=invitation["email"])
    return InvitationCreated(**invitation, token=token)


@router.patch("/api/admin/users/{user_id}/role", response_model=UserView)
def update_user_role(
    user_id: str,
    payload: UserRoleUpdate,
    request: Request,
    principal: Principal = Depends(admin),
) -> UserView:
    if user_id == principal.user_id and payload.role != "admin":
        raise HTTPException(status_code=400, detail="不能降低当前登录管理员自己的角色。")
    user = service.db.update_user_role(user_id, principal.tenant_id, payload.role)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在。")
    service.db.revoke_user_sessions(user_id)
    write_audit(request, principal, "user.role.update", user_id, role=payload.role)
    return _user_view(user)


@router.patch("/api/admin/users/{user_id}/status", response_model=UserView)
def update_user_status(
    user_id: str,
    payload: UserStatusUpdate,
    request: Request,
    principal: Principal = Depends(admin),
) -> UserView:
    if user_id == principal.user_id and payload.status != "active":
        raise HTTPException(status_code=400, detail="不能停用当前登录管理员。")
    user = service.db.set_user_status(user_id, principal.tenant_id, payload.status)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在。")
    write_audit(request, principal, "user.status.update", user_id, status=payload.status)
    return _user_view(user)
