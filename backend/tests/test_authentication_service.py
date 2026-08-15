import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from backend.auth import AuthenticationError, AuthenticationService
from backend.auth.cookies import secure_cookie
from backend.core.auth import AuthManager
from backend.database.sqlite import Database


def settings():
    return SimpleNamespace(
        auth_enabled=True,
        api_keys_json='{"service-key":{"user_id":"service","tenant_id":"tenant-a","name":"service","role":"admin"}}',
        auth_cookie_name="rag_session",
        auth_session_hours=12,
        auth_invitation_hours=72,
    )


def request_with_cookie(token: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/admin/users",
            "headers": [(b"cookie", f"rag_session={token}".encode("ascii"))],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        }
    )


def request_with_origin(origin: str, forwarded_proto: str = "") -> Request:
    headers = [(b"origin", origin.encode("ascii"))]
    if forwarded_proto:
        headers.append((b"x-forwarded-proto", forwarded_proto.encode("ascii")))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/auth/login",
            "headers": headers,
            "query_string": b"",
            "server": ("127.0.0.1", 8000),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        }
    )


def test_cookie_security_uses_browser_origin_not_forwarded_header():
    assert secure_cookie(request_with_origin("http://localhost:3000", "https")) is False
    assert secure_cookie(request_with_origin("https://knowledge.example.com")) is True


def test_login_refresh_logout_and_disabled_account(tmp_path):
    db = Database(tmp_path / "auth.db")
    auth = AuthenticationService(db, settings())
    user = auth.seed_account(
        "tenant-a", "viewer@example.com", "Viewer", "viewer", "StrongPass123", False
    )

    with pytest.raises(AuthenticationError):
        auth.login("viewer@example.com", "wrong-password", "127.0.0.1", "pytest")

    first = auth.login("VIEWER@example.com", "StrongPass123", "127.0.0.1", "pytest")
    assert auth.resolve_session(first.token)["user_id"] == user["id"]

    second = auth.refresh(first.token, "127.0.0.1", "pytest")
    assert auth.resolve_session(first.token) is None
    assert auth.resolve_session(second.token)["user_id"] == user["id"]

    auth.logout(second.token)
    assert auth.resolve_session(second.token) is None

    db.set_user_status(user["id"], "tenant-a", "disabled")
    with pytest.raises(AuthenticationError):
        auth.login("viewer@example.com", "StrongPass123", "127.0.0.1", "pytest")


def test_invitation_is_single_use(tmp_path):
    db = Database(tmp_path / "invite.db")
    auth = AuthenticationService(db, settings())
    admin = auth.seed_account(
        "tenant-a", "admin@example.com", "Admin", "admin", "AdminPass123", False
    )
    invitation, token = auth.create_invitation(
        "tenant-a", admin["id"], "new@example.com", "New Member", "editor"
    )
    result = auth.accept_invitation(token, "MemberPass123", None, "127.0.0.1", "pytest")
    assert result.user["role"] == "editor"
    assert db.get_invitation(invitation["token_hash"]) is None
    with pytest.raises(AuthenticationError):
        auth.accept_invitation(token, "MemberPass123", None, "127.0.0.1", "pytest")


def test_cookie_session_still_enforces_required_role(tmp_path):
    db = Database(tmp_path / "rbac.db")
    auth = AuthenticationService(db, settings())
    auth.seed_account(
        "tenant-a", "viewer@example.com", "Viewer", "viewer", "StrongPass123", False
    )
    session = auth.login("viewer@example.com", "StrongPass123", "127.0.0.1", "pytest")
    manager = AuthManager(settings(), resolve_session=auth.resolve_session)

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(manager.require("admin")(request_with_cookie(session.token)))
    assert exc_info.value.status_code == 403

    principal = asyncio.run(manager.require("viewer")(request_with_cookie(session.token)))
    assert principal.role == "viewer"


def test_must_change_password_blocks_business_routes(tmp_path):
    db = Database(tmp_path / "must-change.db")
    auth = AuthenticationService(db, settings())
    auth.seed_account(
        "tenant-a", "new@example.com", "New User", "viewer", "Temporary123", True
    )
    session = auth.login("new@example.com", "Temporary123", "127.0.0.1", "pytest")
    manager = AuthManager(settings(), resolve_session=auth.resolve_session)

    request = request_with_cookie(session.token)
    request.scope["path"] = "/api/documents"
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(manager.require("viewer")(request))
    assert exc_info.value.status_code == 403
    assert "修改密码" in exc_info.value.detail
