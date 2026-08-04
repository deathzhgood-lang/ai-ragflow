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
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL DEFAULT 'local-demo',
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
                "documents",
                "owner_id",
                "TEXT NOT NULL DEFAULT 'local-demo'",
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
            now = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """INSERT INTO users (id, display_name, role, created_at, updated_at)
                VALUES ('local-demo', '本地演示用户', 'admin', ?, ?)
                ON CONFLICT(id) DO NOTHING""",
                (now, now),
            )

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

    def ensure_user(self, user_id: str, display_name: str, role: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO users (id, display_name, role, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    display_name=excluded.display_name,
                    role=excluded.role,
                    updated_at=excluded.updated_at""",
                (user_id, display_name, role, now, now),
            )

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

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
        return item

    def list_documents(
        self,
        embedding_profile: str | None = None,
        owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if embedding_profile:
            clauses.append("embedding_profile = ?")
            params.append(embedding_profile)
        if owner_id:
            clauses.append("owner_id = ?")
            params.append(owner_id)
        query = "SELECT * FROM documents"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._document(row) for row in rows]

    def get_document(
        self,
        document_id: str,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        query = "SELECT * FROM documents WHERE id = ?"
        params: list[Any] = [document_id]
        if owner_id:
            query += " AND owner_id = ?"
            params.append(owner_id)
        with self._connect() as connection:
            row = connection.execute(query, params).fetchone()
        return self._document(row) if row else None

    def find_duplicate(
        self,
        sha256: str,
        embedding_profile: str,
        owner_id: str = "local-demo",
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM documents
                WHERE sha256 = ? AND embedding_profile = ? AND owner_id = ?
                ORDER BY created_at DESC LIMIT 1""",
                (sha256, embedding_profile, owner_id),
            ).fetchone()
        return self._document(row) if row else None

    def insert_document(self, document: dict[str, Any], chunks: list[dict[str, Any]]) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO documents
                (id, owner_id, name, file_type, size_bytes, sha256, file_path, status, page_count, chunk_count,
                 embedding_profile, warnings_json, created_at)
                VALUES (:id, :owner_id, :name, :file_type, :size_bytes, :sha256, :file_path, :status, :page_count,
                        :chunk_count, :embedding_profile, :warnings_json, :created_at)""",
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
                owner_id=:owner_id, name=:name, file_type=:file_type, size_bytes=:size_bytes, sha256=:sha256,
                file_path=:file_path, status=:status, page_count=:page_count, chunk_count=:chunk_count,
                embedding_profile=:embedding_profile, warnings_json=:warnings_json, created_at=:created_at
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
            SELECT c.*, d.name AS document_name
            FROM chunks c JOIN documents d ON d.id = c.document_id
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
                f"""SELECT c.*, d.name AS document_name
                FROM chunks c JOIN documents d ON d.id = c.document_id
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
        with self._lock, self._connect() as connection:
            connection.execute(
                """INSERT INTO audit_logs
                (request_id, actor_id, actor, role, action, resource, outcome, detail_json, created_at)
                VALUES (:request_id, :actor_id, :actor, :role, :action, :resource, :outcome, :detail_json, :created_at)""",
                entry,
            )

    def list_audit_logs(
        self,
        limit: int = 100,
        actor_id: str | None = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM audit_logs"
        params: list[Any] = []
        if actor_id:
            query += " WHERE actor_id = ?"
            params.append(actor_id)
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
