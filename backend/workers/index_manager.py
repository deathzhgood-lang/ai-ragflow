from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from backend.database.sqlite import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class BackgroundIndexManager:
    def __init__(self, db: Database, workers: int = 1):
        self.db = db
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="rag-index")
        self.db.fail_interrupted_jobs(_now())

    def submit(
        self,
        kind: str,
        filename: str | None,
        document_id: str | None,
        work: Callable[[], dict],
        owner_id: str = "local-demo",
    ) -> dict:
        job_id = str(uuid.uuid4())
        self.db.create_job(
            {
                "id": job_id,
                "owner_id": owner_id,
                "kind": kind,
                "status": "queued",
                "document_id": document_id,
                "filename": filename,
                "progress": 0,
                "result_json": None,
                "error": None,
                "created_at": _now(),
                "started_at": None,
                "finished_at": None,
            }
        )
        self.executor.submit(self._run, job_id, work)
        return self.db.get_job(job_id, owner_id) or {
            "id": job_id,
            "owner_id": owner_id,
            "status": "queued",
        }

    def _run(self, job_id: str, work: Callable[[], dict]) -> None:
        self.db.update_job(job_id, status="running", progress=10, started_at=_now())
        try:
            result = work()
            document_id = result.get("id") if isinstance(result, dict) else None
            self.db.update_job(
                job_id,
                status="completed",
                progress=100,
                result_json=json.dumps(result, ensure_ascii=False),
                document_id=document_id,
                finished_at=_now(),
            )
        except Exception as exc:
            self.db.update_job(
                job_id,
                status="failed",
                progress=100,
                error=f"{type(exc).__name__}: {exc}",
                finished_at=_now(),
            )

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=False)
