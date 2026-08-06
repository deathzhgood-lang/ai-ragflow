from __future__ import annotations

import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.database.sqlite import Database


class KnowledgeService:
    """Owns knowledge-space lifecycle and tenant-safe retrieval scopes."""

    def __init__(self, database: Database):
        self.db = database

    @staticmethod
    def _slug(value: str) -> str:
        normalized = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
        return normalized or f"space-{uuid.uuid4().hex[:8]}"

    _LEVEL = {"viewer": 1, "editor": 2, "admin": 3}

    def access_level(
        self,
        tenant_id: str,
        space: dict[str, Any],
        user_id: str,
        role: str,
    ) -> str | None:
        if space["owner_id"] != tenant_id:
            return None
        if role == "admin" or space["owner_user_id"] == user_id:
            return "admin"
        explicit = self.db.get_space_permission(
            space["id"], tenant_id, user_id, role
        )
        if explicit:
            return explicit
        if space["visibility"] == "public":
            return "viewer"
        return None

    def list_spaces(
        self,
        tenant_id: str,
        user_id: str | None = None,
        role: str = "admin",
    ) -> list[dict[str, Any]]:
        self.db.ensure_default_space(tenant_id)
        actor = user_id or tenant_id
        spaces = self.db.list_knowledge_spaces(tenant_id)
        visible: list[dict[str, Any]] = []
        for space in spaces:
            permission = self.access_level(tenant_id, space, actor, role)
            if permission:
                visible.append({**space, "permission": permission})
        return visible

    def get_space(
        self,
        tenant_id: str,
        space_id: str,
        user_id: str | None = None,
        role: str = "admin",
        minimum_permission: str = "viewer",
    ) -> dict[str, Any]:
        space = self.db.get_knowledge_space(space_id, tenant_id)
        if not space or space["status"] != "active":
            raise KeyError(space_id)
        permission = self.access_level(
            tenant_id, space, user_id or tenant_id, role
        )
        if not permission or self._LEVEL[permission] < self._LEVEL[minimum_permission]:
            raise PermissionError(space_id)
        return {**space, "permission": permission}

    def create_space(
        self,
        tenant_id: str,
        *,
        name: str,
        type: str,
        description: str = "",
        visibility: str = "restricted",
        owner_user_id: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        space = {
            "id": str(uuid.uuid4()),
            "owner_id": tenant_id,
            "name": name.strip(),
            "slug": self._slug(name),
            "type": type.strip() or "engineering",
            "description": description.strip(),
            "visibility": visibility,
            "status": "active",
            "owner_user_id": owner_user_id or tenant_id,
            "created_at": now,
            "updated_at": now,
        }
        try:
            created = self.db.create_knowledge_space(space)
            self.db.set_space_permission(
                created["id"],
                tenant_id,
                "user",
                created["owner_user_id"],
                "admin",
                created["owner_user_id"],
            )
            return {**created, "permission": "admin"}
        except sqlite3.IntegrityError as exc:
            raise ValueError("同名知识域已存在，请更换名称。") from exc

    def update_space(
        self,
        tenant_id: str,
        space_id: str,
        updates: dict[str, Any],
        user_id: str | None = None,
        role: str = "admin",
    ) -> dict[str, Any]:
        self.get_space(
            tenant_id, space_id, user_id, role, minimum_permission="admin"
        )
        if "name" in updates and updates["name"]:
            updates["name"] = updates["name"].strip()
            updates.setdefault("slug", self._slug(updates["name"]))
        try:
            result = self.db.update_knowledge_space(space_id, tenant_id, updates)
        except sqlite3.IntegrityError as exc:
            raise ValueError("同名知识域已存在，请更换名称。") from exc
        if not result:
            raise KeyError(space_id)
        return {**result, "permission": "admin"}

    def archive_space(
        self,
        tenant_id: str,
        space_id: str,
        user_id: str | None = None,
        role: str = "admin",
    ) -> bool:
        self.get_space(
            tenant_id, space_id, user_id, role, minimum_permission="admin"
        )
        return self.db.archive_knowledge_space(space_id, tenant_id)

    def grant_permission(
        self,
        tenant_id: str,
        space_id: str,
        actor_user_id: str,
        actor_role: str,
        *,
        subject_type: str,
        subject_id: str,
        permission: str,
    ) -> dict[str, Any]:
        self.get_space(
            tenant_id,
            space_id,
            actor_user_id,
            actor_role,
            minimum_permission="admin",
        )
        return self.db.set_space_permission(
            space_id,
            tenant_id,
            subject_type,
            subject_id,
            permission,
            actor_user_id,
        )

    def list_permissions(
        self,
        tenant_id: str,
        space_id: str,
        user_id: str,
        role: str,
    ) -> list[dict[str, Any]]:
        self.get_space(
            tenant_id, space_id, user_id, role, minimum_permission="admin"
        )
        return self.db.list_space_permissions(space_id, tenant_id)

    def revoke_permission(
        self,
        tenant_id: str,
        space_id: str,
        actor_user_id: str,
        actor_role: str,
        subject_type: str,
        subject_id: str,
    ) -> bool:
        space = self.get_space(
            tenant_id,
            space_id,
            actor_user_id,
            actor_role,
            minimum_permission="admin",
        )
        if subject_type == "user" and subject_id == space["owner_user_id"]:
            raise ValueError("不能移除知识域所有者的管理权限。")
        return self.db.delete_space_permission(
            space_id, tenant_id, subject_type, subject_id
        )

    def select_space_ids(
        self,
        tenant_id: str,
        user_id: str,
        role: str,
        requested_space_ids: list[str] | None,
        recommended_types: tuple[str, ...] | list[str] | None = None,
    ) -> list[str]:
        accessible = self.list_spaces(tenant_id, user_id, role)
        by_id = {space["id"]: space for space in accessible}
        if requested_space_ids is not None:
            selected: list[str] = []
            for space_id in dict.fromkeys(requested_space_ids):
                if space_id not in by_id:
                    raise PermissionError(space_id)
                selected.append(space_id)
            return selected
        preferred = set(recommended_types or [])
        routed = [
            space["id"] for space in accessible if space["type"] in preferred
        ]
        return routed or list(by_id)

    def resolve_document_scope(
        self,
        tenant_id: str,
        space_ids: list[str] | None,
        document_ids: list[str] | None,
        user_id: str | None = None,
        role: str = "admin",
        recommended_types: tuple[str, ...] | list[str] | None = None,
    ) -> list[str] | None:
        if user_id is None and space_ids is None:
            return document_ids
        unique_spaces = self.select_space_ids(
            tenant_id,
            user_id or tenant_id,
            role,
            space_ids,
            recommended_types,
        )
        if not unique_spaces:
            return []
        allowed = set(self.db.document_ids_for_spaces(tenant_id, unique_spaces))
        if document_ids is None:
            return sorted(allowed)
        return [document_id for document_id in document_ids if document_id in allowed]
