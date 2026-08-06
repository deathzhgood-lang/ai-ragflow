import asyncio
from dataclasses import replace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from backend.core.auth import AuthManager
from backend.core.config import get_settings


def _request(api_key: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"x-api-key", api_key.encode())],
            "query_string": b"",
            "server": ("test", 80),
            "client": ("test", 123),
            "scheme": "http",
        }
    )


def test_role_permissions_and_invalid_key(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    settings = replace(
        get_settings(),
        auth_enabled=True,
        api_keys_json='{"editor-secret":{"name":"indexer","role":"editor"},"admin-secret":"admin"}',
    )
    manager = AuthManager(settings)
    principal = asyncio.run(manager.require("editor")(_request("editor-secret")))
    assert principal.user_id
    assert principal.tenant_id == principal.user_id
    assert principal.name == "indexer"
    assert principal.role == "editor"

    with pytest.raises(HTTPException) as forbidden:
        asyncio.run(manager.require("admin")(_request("editor-secret")))
    assert forbidden.value.status_code == 403

    with pytest.raises(HTTPException) as unauthorized:
        asyncio.run(manager.require("viewer")(_request("wrong")))
    assert unauthorized.value.status_code == 401


def test_auth_principal_has_stable_explicit_user_id(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    settings = replace(
        get_settings(),
        auth_enabled=True,
        api_keys_json=(
            '{"member-secret":'
            '{"user_id":"team-member-01","name":"成员一","role":"viewer"}}'
        ),
    )
    users = []
    manager = AuthManager(settings, lambda *args: users.append(args))

    principal = asyncio.run(manager.require("viewer")(_request("member-secret")))

    assert principal.user_id == "team-member-01"
    assert principal.tenant_id == "team-member-01"
    assert users == [("team-member-01", "成员一", "viewer", "team-member-01")]


def test_auth_supports_shared_enterprise_tenant(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    settings = replace(
        get_settings(),
        auth_enabled=True,
        api_keys_json=(
            '{"member-secret":'
            '{"user_id":"member-02","tenant_id":"enterprise-a",'
            '"name":"成员二","role":"editor"}}'
        ),
    )
    manager = AuthManager(settings)
    principal = asyncio.run(manager.require("viewer")(_request("member-secret")))
    assert principal.user_id == "member-02"
    assert principal.tenant_id == "enterprise-a"
