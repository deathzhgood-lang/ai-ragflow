from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    email TEXT,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    last_login_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tenants (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_credentials (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    password_hash TEXT NOT NULL,
                    must_change_password INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_sessions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    token_hash TEXT NOT NULL UNIQUE,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT,
                    user_agent TEXT,
                    ip_address TEXT,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS auth_sessions_user_active_idx
                    ON auth_sessions(user_id, expires_at, revoked_at);
                CREATE TABLE IF NOT EXISTS invitations (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL REFERENCES tenants(id),
                    email TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    expires_at TEXT NOT NULL,
                    accepted_at TEXT,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS invitations_tenant_created_idx
                    ON invitations(tenant_id, created_at DESC);
                CREATE TABLE IF NOT EXISTS knowledge_spaces (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    type TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    visibility TEXT NOT NULL DEFAULT 'restricted',
                    status TEXT NOT NULL DEFAULT 'active',
                    owner_user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(owner_id, slug)
                );
                CREATE TABLE IF NOT EXISTS knowledge_space_permissions (
                    space_id TEXT NOT NULL REFERENCES knowledge_spaces(id) ON DELETE CASCADE,
                    tenant_id TEXT NOT NULL,
                    subject_type TEXT NOT NULL CHECK(subject_type IN ('user', 'role')),
                    subject_id TEXT NOT NULL,
                    permission TEXT NOT NULL CHECK(permission IN ('viewer', 'editor', 'admin')),
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(space_id, subject_type, subject_id)
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL DEFAULT 'local-demo',
                    space_id TEXT,
                    name TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    status TEXT NOT NULL,
                    page_count INTEGER NOT NULL DEFAULT 0,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    embedding_profile TEXT NOT NULL,
                    warnings_json TEXT NOT NULL DEFAULT '[]',
                    document_version TEXT,
                    author TEXT,
                    source_updated_at TEXT,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    lifecycle_status TEXT NOT NULL DEFAULT 'active',
                    document_type TEXT NOT NULL DEFAULT 'general',
                    service_name TEXT,
                    access_level TEXT NOT NULL DEFAULT 'tenant',
                    allowed_users_json TEXT NOT NULL DEFAULT '[]',
                    allowed_groups_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS documents_sha_idx ON documents(sha256, embedding_profile);
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    heading TEXT,
                    page_start INTEGER,
                    page_end INTEGER,
                    char_count INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    embedding_profile TEXT NOT NULL,
                    UNIQUE(document_id, chunk_index)
                );
                CREATE INDEX IF NOT EXISTS chunks_document_idx ON chunks(document_id, chunk_index);
                CREATE INDEX IF NOT EXISTS chunks_profile_idx ON chunks(embedding_profile);
                CREATE TABLE IF NOT EXISTS index_jobs (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL DEFAULT 'local-demo',
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    document_id TEXT,
                    filename TEXT,
                    progress INTEGER NOT NULL DEFAULT 0,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT
                );
                CREATE INDEX IF NOT EXISTS index_jobs_created_idx ON index_jobs(created_at DESC);
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT,
                    actor_id TEXT NOT NULL DEFAULT 'local-demo',
                    tenant_id TEXT NOT NULL DEFAULT 'local-demo',
                    actor TEXT NOT NULL,
                    role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    resource TEXT,
                    outcome TEXT NOT NULL,
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS audit_logs_created_idx ON audit_logs(created_at DESC);
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS conversations_user_updated_idx
                    ON conversations(user_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    grounded INTEGER,
                    mode TEXT,
                    router_json TEXT,
                    elapsed_ms INTEGER,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS messages_conversation_created_idx
                    ON messages(conversation_id, created_at, id);
                """
            )
            self._ensure_column(
                connection,
                "users",
                "tenant_id",
                "TEXT",
            )
            self._ensure_column(connection, "users", "email", "TEXT")
            self._ensure_column(
                connection,
                "users",
                "status",
                "TEXT NOT NULL DEFAULT 'active'",
            )
            self._ensure_column(connection, "users", "last_login_at", "TEXT")
            connection.execute(
                "UPDATE users SET tenant_id = id WHERE tenant_id IS NULL OR tenant_id = ''"
            )
            self._ensure_column(
                connection,
                "documents",
                "owner_id",
                "TEXT NOT NULL DEFAULT 'local-demo'",
            )
            self._ensure_column(connection, "documents", "space_id", "TEXT")
            self._ensure_column(connection, "documents", "document_version", "TEXT")
            self._ensure_column(connection, "documents", "author", "TEXT")
            self._ensure_column(connection, "documents", "source_updated_at", "TEXT")
            self._ensure_column(
                connection,
                "documents",
                "tags_json",
                "TEXT NOT NULL DEFAULT '[]'",
            )
            self._ensure_column(
                connection,
                "documents",
                "lifecycle_status",
                "TEXT NOT NULL DEFAULT 'active'",
            )
            self._ensure_column(
                connection, "documents", "document_type", "TEXT NOT NULL DEFAULT 'general'"
            )
            self._ensure_column(connection, "documents", "service_name", "TEXT")
            self._ensure_column(
                connection, "documents", "access_level", "TEXT NOT NULL DEFAULT 'tenant'"
            )
            self._ensure_column(
                connection, "documents", "allowed_users_json", "TEXT NOT NULL DEFAULT '[]'"
            )
            self._ensure_column(
                connection, "documents", "allowed_groups_json", "TEXT NOT NULL DEFAULT '[]'"
            )
            self._ensure_column(
                connection,
                "index_jobs",
                "owner_id",
                "TEXT NOT NULL DEFAULT 'local-demo'",
            )
            self._ensure_column(
                connection,
                "audit_logs",
                "actor_id",
                "TEXT NOT NULL DEFAULT 'local-demo'",
            )
            self._ensure_column(
                connection,
                "audit_logs",
                "tenant_id",
                "TEXT NOT NULL DEFAULT 'local-demo'",
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS documents_owner_profile_idx "
                "ON documents(owner_id, embedding_profile, created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS documents_owner_sha_idx "
                "ON documents(owner_id, sha256, embedding_profile)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS index_jobs_owner_created_idx "
                "ON index_jobs(owner_id, created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS knowledge_spaces_owner_status_idx "
                "ON knowledge_spaces(owner_id, status, updated_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS documents_owner_space_idx "
                "ON documents(owner_id, space_id, created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS knowledge_space_permissions_subject_idx "
                "ON knowledge_space_permissions(tenant_id, subject_type, subject_id, permission)"
            )
            connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique_idx "
                "ON users(lower(email)) WHERE email IS NOT NULL AND email != ''"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS users_tenant_status_idx "
                "ON users(tenant_id, status, created_at DESC)"
            )
            now = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """INSERT INTO tenants (id, name, status, created_at, updated_at)
                VALUES ('local-demo', '知流智能科技', 'active', ?, ?)
                ON CONFLICT(id) DO NOTHING""",
                (now, now),
            )
            connection.execute(
                """INSERT INTO users (id, tenant_id, display_name, role, created_at, updated_at)
                VALUES ('local-demo', 'local-demo', '本地演示用户', 'admin', ?, ?)
                ON CONFLICT(id) DO NOTHING""",
                (now, now),
            )
            default_space = self._ensure_default_space_in_connection(
                connection,
                "local-demo",
                now,
            )
            connection.execute(
                "UPDATE documents SET space_id = ? WHERE owner_id = ? AND (space_id IS NULL OR space_id = '')",
                (default_space["id"], "local-demo"),
            )
            self._ensure_space_permission_in_connection(
                connection,
                default_space["id"],
                "local-demo",
                "user",
                "local-demo",
                "admin",
                "local-demo",
                now,
            )
            connection.execute("PRAGMA optimize")

    @staticmethod
    def _ensure_column(
        connection: sqlite3.Connection,
        table: str,
        column: str,
        definition: str,
    ) -> None:
        existing = {
            row[1]
            for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in existing:
            connection.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
            )

    def ensure_user(
        self,
        user_id: str,
        display_name: str,
        role: str,
        tenant_id: str | None = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        tenant = tenant_id or user_id
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO users (id, tenant_id, display_name, role, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    tenant_id=excluded.tenant_id,
                    display_name=excluded.display_name,
                    role=excluded.role,
                    updated_at=excluded.updated_at""",
                (user_id, tenant, display_name, role, now, now),
            )
            default_space = self._ensure_default_space_in_connection(
                connection, tenant, now
            )
            connection.execute(
                "UPDATE documents SET space_id = ? "
                "WHERE owner_id = ? AND (space_id IS NULL OR space_id = '')",
                (default_space["id"], tenant),
            )
            if default_space["owner_user_id"] == tenant:
                connection.execute(
                    "UPDATE knowledge_spaces SET owner_user_id = ? WHERE id = ?",
                    (user_id, default_space["id"]),
                )
            self._ensure_space_permission_in_connection(
                connection,
                default_space["id"],
                tenant,
                "user",
                user_id,
                "admin" if role == "admin" else role,
                user_id,
                now,
            )

    @staticmethod
    def _default_space_id(owner_id: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"rag-space:{owner_id}:ai-expert"))

    @classmethod
    def _ensure_default_space_in_connection(
        cls,
        connection: sqlite3.Connection,
        owner_id: str,
        now: str,
    ) -> dict[str, Any]:
        space_id = cls._default_space_id(owner_id)
        connection.execute(
            """INSERT INTO knowledge_spaces
            (id, owner_id, name, slug, type, description, visibility, status,
             owner_user_id, created_at, updated_at)
            VALUES (?, ?, ?, 'ai-expert', 'engineering', ?, 'restricted',
                    'active', ?, ?, ?)
            ON CONFLICT(owner_id, slug) DO NOTHING""",
            (
                space_id,
                owner_id,
                "AI Expert 现有知识",
                "由现有知识库自动迁移的默认知识域",
                owner_id,
                now,
                now,
            ),
        )
        row = connection.execute(
            "SELECT * FROM knowledge_spaces WHERE owner_id = ? AND slug = 'ai-expert'",
            (owner_id,),
        ).fetchone()
        return dict(row)

    def ensure_default_space(self, owner_id: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            space = self._ensure_default_space_in_connection(connection, owner_id, now)
            connection.execute(
                "UPDATE documents SET space_id = ? WHERE owner_id = ? AND (space_id IS NULL OR space_id = '')",
                (space["id"], owner_id),
            )
        return space

    @staticmethod
    def _ensure_space_permission_in_connection(
        connection: sqlite3.Connection,
        space_id: str,
        tenant_id: str,
        subject_type: str,
        subject_id: str,
        permission: str,
        created_by: str,
        created_at: str,
    ) -> None:
        connection.execute(
            """INSERT INTO knowledge_space_permissions
            (space_id, tenant_id, subject_type, subject_id, permission, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(space_id, subject_type, subject_id) DO UPDATE SET
                permission=excluded.permission,
                created_by=excluded.created_by,
                created_at=excluded.created_at""",
            (
                space_id,
                tenant_id,
                subject_type,
                subject_id,
                permission,
                created_by,
                created_at,
            ),
        )

    def set_space_permission(
        self,
        space_id: str,
        tenant_id: str,
        subject_type: str,
        subject_id: str,
        permission: str,
        created_by: str,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            self._ensure_space_permission_in_connection(
                connection,
                space_id,
                tenant_id,
                subject_type,
                subject_id,
                permission,
                created_by,
                now,
            )
            row = connection.execute(
                """SELECT * FROM knowledge_space_permissions
                WHERE space_id = ? AND subject_type = ? AND subject_id = ?""",
                (space_id, subject_type, subject_id),
            ).fetchone()
        return dict(row)

    def list_space_permissions(
        self,
        space_id: str,
        tenant_id: str,
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT * FROM knowledge_space_permissions
                WHERE space_id = ? AND tenant_id = ?
                ORDER BY subject_type, subject_id""",
                (space_id, tenant_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_space_permission(
        self,
        space_id: str,
        tenant_id: str,
        subject_type: str,
        subject_id: str,
    ) -> bool:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """DELETE FROM knowledge_space_permissions
                WHERE space_id = ? AND tenant_id = ?
                  AND subject_type = ? AND subject_id = ?""",
                (space_id, tenant_id, subject_type, subject_id),
            )
        return cursor.rowcount > 0

    def get_space_permission(
        self,
        space_id: str,
        tenant_id: str,
        user_id: str,
        role: str,
    ) -> str | None:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT permission FROM knowledge_space_permissions
                WHERE space_id = ? AND tenant_id = ? AND (
                    (subject_type = 'user' AND subject_id = ?)
                    OR (subject_type = 'role' AND subject_id = ?)
                )""",
                (space_id, tenant_id, user_id, role),
            ).fetchall()
        level = {"viewer": 1, "editor": 2, "admin": 3}
        permissions = [row["permission"] for row in rows]
        return max(permissions, key=lambda item: level[item]) if permissions else None

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT u.*, c.password_hash, c.must_change_password
                FROM users u
                JOIN user_credentials c ON c.user_id = u.id
                WHERE lower(u.email) = lower(?)""",
                (email.strip(),),
            ).fetchone()
        return dict(row) if row else None

    def get_user_auth(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT u.*, c.password_hash, c.must_change_password
                FROM users u
                JOIN user_credentials c ON c.user_id = u.id
                WHERE u.id = ?""",
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

    def create_user_account(
        self,
        *,
        user_id: str,
        tenant_id: str,
        email: str,
        display_name: str,
        role: str,
        password_hash: str,
        must_change_password: bool = False,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO tenants (id, name, status, created_at, updated_at)
                VALUES (?, ?, 'active', ?, ?)
                ON CONFLICT(id) DO NOTHING""",
                (tenant_id, tenant_id, now, now),
            )
            connection.execute(
                """INSERT INTO users
                (id, tenant_id, email, display_name, role, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'active', ?, ?)""",
                (user_id, tenant_id, email.strip().lower(), display_name.strip(), role, now, now),
            )
            connection.execute(
                """INSERT INTO user_credentials
                (user_id, password_hash, must_change_password, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)""",
                (user_id, password_hash, int(must_change_password), now, now),
            )
        return self.get_user(user_id) or {}

    def list_tenant_users(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT u.*, COALESCE(c.must_change_password, 0) AS must_change_password
                FROM users u
                LEFT JOIN user_credentials c ON c.user_id = u.id
                WHERE u.tenant_id = ?
                ORDER BY CASE u.role WHEN 'admin' THEN 1 WHEN 'editor' THEN 2 ELSE 3 END,
                         u.created_at""",
                (tenant_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def update_user_role(self, user_id: str, tenant_id: str, role: str) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE users SET role = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                (role, now, user_id, tenant_id),
            )
        return self.get_user(user_id)

    def set_user_status(self, user_id: str, tenant_id: str, status: str) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE users SET status = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                (status, now, user_id, tenant_id),
            )
            if status != "active":
                connection.execute(
                    "UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                    (now, user_id),
                )
        return self.get_user(user_id)

    def set_user_password(
        self,
        user_id: str,
        password_hash: str,
        must_change_password: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            connection.execute(
                """UPDATE user_credentials
                SET password_hash = ?, must_change_password = ?, updated_at = ?
                WHERE user_id = ?""",
                (password_hash, int(must_change_password), now, user_id),
            )

    def mark_user_login(self, user_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE users SET last_login_at = ?, updated_at = ? WHERE id = ?",
                (now, now, user_id),
            )

    def create_auth_session(self, session: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO auth_sessions
                (id, user_id, token_hash, expires_at, revoked_at, user_agent,
                 ip_address, created_at, last_seen_at)
                VALUES (:id, :user_id, :token_hash, :expires_at, :revoked_at,
                        :user_agent, :ip_address, :created_at, :last_seen_at)""",
                session,
            )

    def get_auth_session(self, token_hash: str) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.*, u.tenant_id, u.email, u.display_name, u.role, u.status,
                          COALESCE(c.must_change_password, 0) AS must_change_password
                FROM auth_sessions s
                JOIN users u ON u.id = s.user_id
                JOIN user_credentials c ON c.user_id = u.id
                WHERE s.token_hash = ? AND s.revoked_at IS NULL
                  AND s.expires_at > ? AND u.status = 'active'""",
                (token_hash, now),
            ).fetchone()
        return dict(row) if row else None

    def revoke_auth_session(self, token_hash: str) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                (now, token_hash),
            )
        return cursor.rowcount > 0

    def revoke_user_sessions(self, user_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (now, user_id),
            )

    def create_invitation(self, invitation: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO invitations
                (id, tenant_id, email, display_name, role, token_hash, expires_at,
                 accepted_at, created_by, created_at)
                VALUES (:id, :tenant_id, :email, :display_name, :role, :token_hash,
                        :expires_at, :accepted_at, :created_by, :created_at)""",
                invitation,
            )

    def get_invitation(self, token_hash: str) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM invitations
                WHERE token_hash = ? AND accepted_at IS NULL AND expires_at > ?""",
                (token_hash, now),
            ).fetchone()
        return dict(row) if row else None

    def accept_invitation(self, invitation_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE invitations SET accepted_at = ? WHERE id = ? AND accepted_at IS NULL",
                (now, invitation_id),
            )

    def list_invitations(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT id, tenant_id, email, display_name, role, expires_at,
                          accepted_at, created_by, created_at
                FROM invitations WHERE tenant_id = ? ORDER BY created_at DESC""",
                (tenant_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _space(row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def list_knowledge_spaces(
        self,
        owner_id: str,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        status_clause = "" if include_archived else "AND ks.status = 'active'"
        with self._connect() as connection:
            rows = connection.execute(
                f"""SELECT ks.*,
                    COUNT(DISTINCT d.id) AS document_count,
                    COALESCE(SUM(d.chunk_count), 0) AS chunk_count,
                    MAX(d.created_at) AS last_document_at
                FROM knowledge_spaces ks
                LEFT JOIN documents d ON d.space_id = ks.id AND d.owner_id = ks.owner_id
                WHERE ks.owner_id = ? {status_clause}
                GROUP BY ks.id
                ORDER BY ks.updated_at DESC, ks.name""",
                (owner_id,),
            ).fetchall()
        return [self._space(row) for row in rows]

    def get_knowledge_space(
        self,
        space_id: str,
        owner_id: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT ks.*,
                    COUNT(DISTINCT d.id) AS document_count,
                    COALESCE(SUM(d.chunk_count), 0) AS chunk_count,
                    MAX(d.created_at) AS last_document_at
                FROM knowledge_spaces ks
                LEFT JOIN documents d ON d.space_id = ks.id AND d.owner_id = ks.owner_id
                WHERE ks.id = ? AND ks.owner_id = ?
                GROUP BY ks.id""",
                (space_id, owner_id),
            ).fetchone()
        return self._space(row) if row else None

    def create_knowledge_space(self, space: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO knowledge_spaces
                (id, owner_id, name, slug, type, description, visibility, status,
                 owner_user_id, created_at, updated_at)
                VALUES (:id, :owner_id, :name, :slug, :type, :description,
                        :visibility, :status, :owner_user_id, :created_at, :updated_at)""",
                space,
            )
        return self.get_knowledge_space(space["id"], space["owner_id"]) or space

    def update_knowledge_space(
        self,
        space_id: str,
        owner_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        allowed = {"name", "slug", "type", "description", "visibility", "status"}
        values = {key: value for key, value in updates.items() if key in allowed}
        if values:
            values["updated_at"] = datetime.now(timezone.utc).isoformat()
            assignments = ", ".join(f"{key} = ?" for key in values)
            with self._lock, self._connect() as connection:
                connection.execute(
                    f"UPDATE knowledge_spaces SET {assignments} WHERE id = ? AND owner_id = ?",
                    [*values.values(), space_id, owner_id],
                )
        return self.get_knowledge_space(space_id, owner_id)

    def archive_knowledge_space(self, space_id: str, owner_id: str) -> bool:
        with self._lock, self._connect() as connection:
            has_documents = connection.execute(
                "SELECT 1 FROM documents WHERE space_id = ? AND owner_id = ? LIMIT 1",
                (space_id, owner_id),
            ).fetchone()
            if has_documents:
                raise ValueError("知识域中仍有文档，不能归档。")
            cursor = connection.execute(
                """UPDATE knowledge_spaces SET status = 'archived', updated_at = ?
                WHERE id = ? AND owner_id = ? AND status = 'active'""",
                (datetime.now(timezone.utc).isoformat(), space_id, owner_id),
            )
        return cursor.rowcount > 0

    def document_ids_for_spaces(
        self,
        owner_id: str,
        space_ids: list[str],
    ) -> list[str]:
        if not space_ids:
            return []
        placeholders = ",".join("?" for _ in space_ids)
        with self._connect() as connection:
            rows = connection.execute(
                f"""SELECT id FROM documents
                WHERE owner_id = ? AND lifecycle_status = 'active'
                  AND space_id IN ({placeholders})""",
                [owner_id, *space_ids],
            ).fetchall()
        return [row["id"] for row in rows]

    def create_conversation(
        self,
        user_id: str,
        title: str,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        conversation_id = str(uuid.uuid4())
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO conversations
                (id, user_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)""",
                (conversation_id, user_id, title.strip()[:80] or "新对话", now, now),
            )
        return self.get_conversation(conversation_id, user_id) or {
            "id": conversation_id,
            "user_id": user_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
        }

    def list_conversations(
        self,
        user_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)
                    AS message_count
                FROM conversations c
                WHERE c.user_id = ?
                ORDER BY c.updated_at DESC
                LIMIT ?""",
                (user_id, max(1, min(200, limit))),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_conversation(
        self,
        conversation_id: str,
        user_id: str,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)
                    AS message_count
                FROM conversations c
                WHERE c.id = ? AND c.user_id = ?""",
                (conversation_id, user_id),
            ).fetchone()
        return dict(row) if row else None

    def rename_conversation(
        self,
        conversation_id: str,
        user_id: str,
        title: str,
    ) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """UPDATE conversations SET title = ?, updated_at = ?
                WHERE id = ? AND user_id = ?""",
                (title.strip()[:80] or "新对话", now, conversation_id, user_id),
            )
        return cursor.rowcount > 0

    def delete_conversation(self, conversation_id: str, user_id: str) -> bool:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
        return cursor.rowcount > 0

    def add_message(
        self,
        conversation_id: str,
        user_id: str,
        role: str,
        content: str,
        *,
        sources: list[dict[str, Any]] | None = None,
        grounded: bool | None = None,
        mode: str | None = None,
        router: dict[str, Any] | None = None,
        elapsed_ms: int | None = None,
    ) -> dict[str, Any]:
        message_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            owned = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if not owned:
                raise KeyError(conversation_id)
            connection.execute(
                """INSERT INTO messages
                (id, conversation_id, role, content, sources_json, grounded,
                 mode, router_json, elapsed_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    message_id,
                    conversation_id,
                    role,
                    content,
                    json.dumps(sources or [], ensure_ascii=False),
                    None if grounded is None else int(grounded),
                    mode,
                    json.dumps(router, ensure_ascii=False) if router else None,
                    elapsed_ms,
                    now,
                ),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ? AND user_id = ?",
                (now, conversation_id, user_id),
            )
        return {
            "id": message_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "sources": sources or [],
            "grounded": grounded,
            "mode": mode,
            "router": router,
            "elapsed_ms": elapsed_ms,
            "created_at": now,
        }

    def list_messages(
        self,
        conversation_id: str,
        user_id: str,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if not self.get_conversation(conversation_id, user_id):
            return []
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT * FROM messages WHERE conversation_id = ?
                ORDER BY created_at, rowid LIMIT ?""",
                (conversation_id, max(1, min(500, limit))),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["sources"] = json.loads(item.pop("sources_json") or "[]")
            item["router"] = json.loads(item.pop("router_json") or "null")
            if item["grounded"] is not None:
                item["grounded"] = bool(item["grounded"])
            items.append(item)
        return items

    @staticmethod
    def _document(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["warnings"] = json.loads(item.pop("warnings_json") or "[]")
        item["tags"] = json.loads(item.pop("tags_json") or "[]")
        item["allowed_users"] = json.loads(item.pop("allowed_users_json") or "[]")
        item["allowed_groups"] = json.loads(item.pop("allowed_groups_json") or "[]")
        return item

    def list_documents(
        self,
        embedding_profile: str | None = None,
        owner_id: str | None = None,
        space_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if embedding_profile:
            clauses.append("embedding_profile = ?")
            params.append(embedding_profile)
        if owner_id:
            clauses.append("d.owner_id = ?")
            params.append(owner_id)
        if space_id:
            clauses.append("d.space_id = ?")
            params.append(space_id)
        query = (
            "SELECT d.*, ks.name AS space_name FROM documents d "
            "LEFT JOIN knowledge_spaces ks ON ks.id = d.space_id"
        )
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY d.created_at DESC"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._document(row) for row in rows]

    def get_document(
        self,
        document_id: str,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        query = (
            "SELECT d.*, ks.name AS space_name FROM documents d "
            "LEFT JOIN knowledge_spaces ks ON ks.id = d.space_id WHERE d.id = ?"
        )
        params: list[Any] = [document_id]
        if owner_id:
            query += " AND d.owner_id = ?"
            params.append(owner_id)
        with self._connect() as connection:
            row = connection.execute(query, params).fetchone()
        return self._document(row) if row else None

    def find_duplicate(
        self,
        sha256: str,
        embedding_profile: str,
        owner_id: str = "local-demo",
        space_id: str | None = None,
    ) -> dict[str, Any] | None:
        clauses = ["d.sha256 = ?", "d.embedding_profile = ?", "d.owner_id = ?"]
        params: list[Any] = [sha256, embedding_profile, owner_id]
        if space_id:
            clauses.append("d.space_id = ?")
            params.append(space_id)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT d.*, ks.name AS space_name FROM documents d "
                "LEFT JOIN knowledge_spaces ks ON ks.id = d.space_id WHERE "
                + " AND ".join(clauses)
                + " ORDER BY d.created_at DESC LIMIT 1",
                params,
            ).fetchone()
        return self._document(row) if row else None

    def insert_document(self, document: dict[str, Any], chunks: list[dict[str, Any]]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO documents
                (id, owner_id, space_id, name, file_type, size_bytes, sha256, file_path, status,
                 page_count, chunk_count, embedding_profile, warnings_json, document_version,
                 author, source_updated_at, tags_json, lifecycle_status, document_type,
                 service_name, access_level, allowed_users_json, allowed_groups_json, created_at)
                VALUES (:id, :owner_id, :space_id, :name, :file_type, :size_bytes, :sha256, :file_path,
                        :status, :page_count, :chunk_count, :embedding_profile, :warnings_json,
                        :document_version, :author, :source_updated_at, :tags_json,
                        :lifecycle_status, :document_type, :service_name, :access_level,
                        :allowed_users_json, :allowed_groups_json, :created_at)""",
                document,
            )
            connection.executemany(
                """INSERT INTO chunks
                (id, document_id, chunk_index, heading, page_start, page_end, char_count, content, embedding_profile)
                VALUES (:id, :document_id, :chunk_index, :heading, :page_start, :page_end, :char_count,
                        :content, :embedding_profile)""",
                chunks,
            )

    def replace_document(self, document: dict[str, Any], chunks: list[dict[str, Any]]) -> None:
        """Atomically replace document metadata and chunks while preserving its stable id."""
        with self._lock, self._connect() as connection:
            connection.execute("DELETE FROM chunks WHERE document_id = ?", (document["id"],))
            connection.execute(
                """UPDATE documents SET
                owner_id=:owner_id, space_id=:space_id, name=:name, file_type=:file_type,
                size_bytes=:size_bytes, sha256=:sha256,
                file_path=:file_path, status=:status, page_count=:page_count, chunk_count=:chunk_count,
                embedding_profile=:embedding_profile, warnings_json=:warnings_json,
                document_version=:document_version, author=:author, source_updated_at=:source_updated_at,
                tags_json=:tags_json, lifecycle_status=:lifecycle_status, created_at=:created_at
                , document_type=:document_type, service_name=:service_name,
                access_level=:access_level, allowed_users_json=:allowed_users_json,
                allowed_groups_json=:allowed_groups_json
                WHERE id=:id""",
                document,
            )
            connection.executemany(
                """INSERT INTO chunks
                (id, document_id, chunk_index, heading, page_start, page_end, char_count, content, embedding_profile)
                VALUES (:id, :document_id, :chunk_index, :heading, :page_start, :page_end, :char_count,
                        :content, :embedding_profile)""",
                chunks,
            )

    def update_document_metadata(
        self,
        document_id: str,
        owner_id: str,
        metadata: dict[str, Any],
    ) -> dict[str, Any] | None:
        allowed = {
            "space_id",
            "document_version",
            "author",
            "source_updated_at",
            "tags_json",
            "lifecycle_status",
            "document_type",
            "service_name",
            "access_level",
            "allowed_users_json",
            "allowed_groups_json",
        }
        values = {key: value for key, value in metadata.items() if key in allowed}
        if values:
            assignments = ", ".join(f"{key} = ?" for key in values)
            with self._lock, self._connect() as connection:
                connection.execute(
                    f"UPDATE documents SET {assignments} WHERE id = ? AND owner_id = ?",
                    [*values.values(), document_id, owner_id],
                )
        return self.get_document(document_id, owner_id)

    def delete_document(
        self,
        document_id: str,
        owner_id: str | None = None,
    ) -> None:
        query = "DELETE FROM documents WHERE id = ?"
        params: list[Any] = [document_id]
        if owner_id:
            query += " AND owner_id = ?"
            params.append(owner_id)
        with self._lock, self._connect() as connection:
            connection.execute(query, params)

    def list_chunks(
        self,
        document_id: str,
        owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        query = """SELECT c.* FROM chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE c.document_id = ?"""
        params: list[Any] = [document_id]
        if owner_id:
            query += " AND d.owner_id = ?"
            params.append(owner_id)
        query += " ORDER BY c.chunk_index"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def chunks_for_profile(self, profile: str, document_ids: list[str] | None = None) -> list[dict[str, Any]]:
        query = """
            SELECT c.*, d.name AS document_name, d.space_id, ks.name AS space_name,
                   d.document_version, d.author, d.source_updated_at, d.lifecycle_status,
                   d.document_type, d.service_name, d.tags_json
            FROM chunks c JOIN documents d ON d.id = c.document_id
            LEFT JOIN knowledge_spaces ks ON ks.id = d.space_id
            WHERE c.embedding_profile = ?
        """
        params: list[Any] = [profile]
        if document_ids:
            placeholders = ",".join("?" for _ in document_ids)
            query += f" AND c.document_id IN ({placeholders})"
            params.extend(document_ids)
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def get_chunks_by_ids(self, chunk_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not chunk_ids:
            return {}
        placeholders = ",".join("?" for _ in chunk_ids)
        with self._connect() as connection:
            rows = connection.execute(
                f"""SELECT c.*, d.name AS document_name, d.space_id, ks.name AS space_name,
                    d.document_version, d.author, d.source_updated_at, d.lifecycle_status,
                    d.document_type, d.service_name, d.tags_json
                FROM chunks c JOIN documents d ON d.id = c.document_id
                LEFT JOIN knowledge_spaces ks ON ks.id = d.space_id
                WHERE c.id IN ({placeholders})""",
                chunk_ids,
            ).fetchall()
        return {row["id"]: dict(row) for row in rows}

    def create_job(self, job: dict[str, Any]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO index_jobs
                (id, owner_id, kind, status, document_id, filename, progress, result_json, error,
                 created_at, started_at, finished_at)
                VALUES (:id, :owner_id, :kind, :status, :document_id, :filename, :progress, :result_json, :error,
                        :created_at, :started_at, :finished_at)""",
                job,
            )

    def update_job(self, job_id: str, **updates: Any) -> None:
        allowed = {"status", "progress", "result_json", "error", "started_at", "finished_at", "document_id"}
        values = {key: value for key, value in updates.items() if key in allowed}
        if not values:
            return
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self._lock, self._connect() as connection:
            connection.execute(
                f"UPDATE index_jobs SET {assignments} WHERE id = ?",
                [*values.values(), job_id],
            )

    @staticmethod
    def _job(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        raw_result = item.pop("result_json")
        item["result"] = json.loads(raw_result) if raw_result else None
        return item

    def get_job(
        self,
        job_id: str,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        query = "SELECT * FROM index_jobs WHERE id = ?"
        params: list[Any] = [job_id]
        if owner_id:
            query += " AND owner_id = ?"
            params.append(owner_id)
        with self._connect() as connection:
            row = connection.execute(query, params).fetchone()
        return self._job(row) if row else None

    def list_jobs(
        self,
        limit: int = 50,
        owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM index_jobs"
        params: list[Any] = []
        if owner_id:
            query += " WHERE owner_id = ?"
            params.append(owner_id)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(200, limit)))
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._job(row) for row in rows]

    def fail_interrupted_jobs(self, finished_at: str) -> int:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """UPDATE index_jobs SET status='failed', error='服务重启导致任务中断', finished_at=?
                WHERE status IN ('queued', 'running')""",
                (finished_at,),
            )
        return cursor.rowcount

    def add_audit_log(self, entry: dict[str, Any]) -> None:
        entry = {"tenant_id": entry.get("actor_id", "local-demo"), **entry}
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO audit_logs
                (request_id, actor_id, tenant_id, actor, role, action, resource, outcome, detail_json, created_at)
                VALUES (:request_id, :actor_id, :tenant_id, :actor, :role, :action, :resource, :outcome, :detail_json, :created_at)""",
                entry,
            )

    def list_audit_logs(
        self,
        limit: int = 100,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM audit_logs"
        params: list[Any] = []
        if tenant_id:
            query += " WHERE tenant_id = ?"
            params.append(tenant_id)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(500, limit)))
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["detail"] = json.loads(item.pop("detail_json") or "{}")
            items.append(item)
        return items

    def statistics(self) -> dict[str, int]:
        with self._connect() as connection:
            documents = connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            chunks = connection.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            queued = connection.execute(
                "SELECT COUNT(*) FROM index_jobs WHERE status IN ('queued', 'running')"
            ).fetchone()[0]
        return {"documents": documents, "chunks": chunks, "active_jobs": queued}
