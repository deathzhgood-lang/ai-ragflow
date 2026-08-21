from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import Request


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in (
            "request_id", "method", "path", "status_code", "elapsed_ms", "actor",
            "query_id", "tenant_hash", "top_k", "evidence_count", "retrieval_ms", "reranker_ms",
            "retrieval_version", "error_code",
        ):
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(log_dir: Path, level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger("rag")
    logger.setLevel(getattr(logging, level, logging.INFO))
    if not logger.handlers:
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_dir / "rag.jsonl", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        console = logging.StreamHandler()
        console.setFormatter(JsonFormatter())
        logger.addHandler(console)
    return logger


class MetricsCollector:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.started_at = time.time()
        self._lock = threading.Lock()
        self._requests = Counter()
        self._latency_ms = defaultdict(float)

    def observe(self, method: str, path: str, status_code: int, elapsed_ms: float) -> None:
        if not self.enabled:
            return
        key = (method, path, status_code)
        with self._lock:
            self._requests[key] += 1
            self._latency_ms[(method, path)] += elapsed_ms

    def snapshot(self) -> dict:
        with self._lock:
            total = sum(self._requests.values())
            errors = sum(count for (_method, _path, status), count in self._requests.items() if status >= 500)
            return {
                "uptime_seconds": round(time.time() - self.started_at, 1),
                "requests_total": total,
                "server_errors_total": errors,
                "requests": [
                    {"method": method, "path": path, "status": status, "count": count}
                    for (method, path, status), count in sorted(self._requests.items())
                ],
            }

    def prometheus(self, database_stats: dict[str, int]) -> str:
        snapshot = self.snapshot()
        lines = [
            "# HELP rag_uptime_seconds Process uptime.",
            "# TYPE rag_uptime_seconds gauge",
            f"rag_uptime_seconds {snapshot['uptime_seconds']}",
            "# HELP rag_http_requests_total HTTP requests by method, path, and status.",
            "# TYPE rag_http_requests_total counter",
        ]
        for row in snapshot["requests"]:
            path = row["path"].replace('"', '\\"')
            lines.append(
                f'rag_http_requests_total{{method="{row["method"]}",path="{path}",status="{row["status"]}"}} {row["count"]}'
            )
        for name, value in database_stats.items():
            lines.append(f"rag_{name} {value}")
        return "\n".join(lines) + "\n"


def install_observability(app, collector: MetricsCollector, logger: logging.Logger) -> None:
    @app.middleware("http")
    async def request_metrics(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = getattr(request.state, "request_id", request_id)
            return response
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000
            collector.observe(request.method, request.url.path, status_code, elapsed_ms)
            principal = getattr(request.state, "principal", None)
            logger.info(
                "request_completed",
                extra={
                    "request_id": getattr(request.state, "request_id", request_id),
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "actor": getattr(principal, "name", "anonymous"),
                },
            )
