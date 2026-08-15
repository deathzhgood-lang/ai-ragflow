from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections import defaultdict, deque


class AuthenticationError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 401):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ServiceTokenAuthenticator:
    """Replaceable service-token boundary; token values are never logged."""

    def __init__(self, token: str, tenant_id: str = ""):
        self._token = token
        self.tenant_id = tenant_id

    def authenticate(self, authorization: str | None, tenant_id: str) -> str:
        if not self._token:
            raise AuthenticationError(
                "service_auth_unconfigured",
                "Service authentication is not configured.",
                503,
            )
        scheme, _, supplied = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not supplied:
            raise AuthenticationError("unauthorized", "A Bearer service token is required.")
        if not hmac.compare_digest(supplied, self._token):
            raise AuthenticationError("unauthorized", "The service token is invalid.")
        if self.tenant_id and not hmac.compare_digest(tenant_id, self.tenant_id):
            raise AuthenticationError(
                "tenant_forbidden",
                "The service token is not authorized for this tenant.",
                403,
            )
        return hashlib.sha256(supplied.encode("utf-8")).hexdigest()[:16]


class SlidingWindowRateLimiter:
    def __init__(self, requests_per_minute: int):
        self.limit = max(1, requests_per_minute)
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            events = self._events[key]
            while events and now - events[0] >= 60:
                events.popleft()
            if len(events) >= self.limit:
                return False
            events.append(now)
            return True

