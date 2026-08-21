from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Callable

from fastapi import HTTPException, Request, status

from .config import Settings


ROLE_LEVEL = {"viewer": 1, "editor": 2, "admin": 3}


@dataclass(frozen=True)
class Principal:
    user_id: str
    tenant_id: str
    name: str
    role: str


class AuthManager:
    def __init__(
        self,
        settings: Settings,
        ensure_user: Callable[[str, str, str, str | None], None] | None = None,
        resolve_session: Callable[[str], dict | None] | None = None,
    ):
        self.enabled = settings.auth_enabled
        self._ensure_user = ensure_user
        self._resolve_session = resolve_session
        self.cookie_name = getattr(settings, "auth_cookie_name", "rag_session")
        self._keys: list[tuple[str, Principal]] = []
        if self.enabled:
            try:
                raw = json.loads(settings.api_keys_json)
            except json.JSONDecodeError as exc:
                raise ValueError(f"RAG_API_KEYS 不是合法 JSON: {exc}") from exc
            if not isinstance(raw, dict) or not raw:
                raise ValueError("AUTH_ENABLED=true 时必须配置非空 RAG_API_KEYS")
            for key, value in raw.items():
                digest = hashlib.sha256(str(key).encode("utf-8")).hexdigest()
                if isinstance(value, str):
                    principal = Principal(
                        user_id=f"api-{digest[:16]}",
                        tenant_id=f"api-{digest[:16]}",
                        name="api-user",
                        role=value,
                    )
                elif isinstance(value, dict):
                    principal = Principal(
                        user_id=str(value.get("user_id") or f"api-{digest[:16]}"),
                        tenant_id=str(
                            value.get("tenant_id")
                            or value.get("organization_id")
                            or value.get("user_id")
                            or f"api-{digest[:16]}"
                        ),
                        name=str(value.get("name") or "api-user"),
                        role=str(value.get("role") or "viewer"),
                    )
                else:
                    raise ValueError("RAG_API_KEYS 的值必须是角色字符串或用户对象")
                if principal.role not in ROLE_LEVEL:
                    raise ValueError(f"未知角色: {principal.role}")
                self._keys.append((digest, principal))

    def require(self, minimum_role: str):
        async def dependency(request: Request) -> Principal:
            if not self.enabled:
                principal = Principal(
                    user_id="local-demo",
                    tenant_id="local-demo",
                    name="本地演示用户",
                    role="admin",
                )
                if self._ensure_user:
                    self._ensure_user(
                        principal.user_id,
                        principal.name,
                        principal.role,
                        principal.tenant_id,
                    )
                request.state.principal = principal
                return principal
            session_token = request.cookies.get(self.cookie_name, "")
            if session_token:
                session = self._resolve_session(session_token) if self._resolve_session else None
                if session is None:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="登录会话已失效，请重新登录。",
                    )
                principal = Principal(
                    user_id=session["user_id"],
                    tenant_id=session["tenant_id"],
                    name=session["display_name"],
                    role=session["role"],
                )
                if ROLE_LEVEL[principal.role] < ROLE_LEVEL[minimum_role]:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="当前角色无权执行此操作",
                    )
                if session.get("must_change_password") and request.url.path not in {
                    "/api/auth/me",
                    "/api/auth/change-password",
                    "/api/auth/logout",
                }:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="首次登录需要先修改密码。",
                    )
                request.state.principal = principal
                request.state.auth_session = session
                return principal
            supplied = request.headers.get("X-API-Key", "")
            authorization = request.headers.get("Authorization", "")
            if not supplied and authorization.lower().startswith("bearer "):
                supplied = authorization[7:].strip()
            supplied_digest = hashlib.sha256(supplied.encode("utf-8")).hexdigest()
            principal = next(
                (candidate for digest, candidate in self._keys if hmac.compare_digest(digest, supplied_digest)),
                None,
            )
            if principal is None:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="缺少或无效的访问密钥")
            if ROLE_LEVEL[principal.role] < ROLE_LEVEL[minimum_role]:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前角色无权执行此操作")
            if self._ensure_user:
                self._ensure_user(
                    principal.user_id,
                    principal.name,
                    principal.role,
                    principal.tenant_id,
                )
            request.state.principal = principal
            return principal

        return dependency
