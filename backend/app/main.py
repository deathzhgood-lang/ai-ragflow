"""Backward-compatible ASGI entry point.

The application now lives in :mod:`backend.api.app`. Keeping this module means
existing uvicorn commands and desktop launch scripts continue to work.
"""

from backend.api.app import app, create_app
from backend.api.dependencies import auth, jobs, logger, metrics, service, settings

__all__ = [
    "app",
    "create_app",
    "auth",
    "jobs",
    "logger",
    "metrics",
    "service",
    "settings",
]
