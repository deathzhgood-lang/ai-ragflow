from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from backend.core.config import Settings
from backend.database.sqlite import Database


class AuthenticationError(ValueError):
    pass


@dataclass(frozen=True)
class SessionResult:
    user: dict
    token: str
    expires_at: str


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    validate_password(password)
    salt = secrets.token_bytes(16)
    work_factor, block_size, parallelism = 2**14, 8, 1
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=work_factor,
        r=block_size,
        p=parallelism,
        dklen=32,
        maxmem=64 * 1024 * 1024,
    )
    return "$".join(
        (
            "scrypt",
            str(work_factor),
            str(block_size),
            str(parallelism),
            base64.urlsafe_b64encode(salt).decode("ascii"),
            base64.urlsafe_b64encode(derived).decode("ascii"),
        )
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, work, block, parallel, salt_text, digest_text = encoded.split("$", 5)
        if algorithm != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_text.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(work),
            r=int(block),
            p=int(parallel),
            dklen=len(expected),
            maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def validate_password(password: str) -> None:
    if len(password) < 10 or len(password) > 128:
        raise AuthenticationError("密码长度必须为 10 到 128 个字符。")
    if not any(character.isalpha() for character in password):
        raise AuthenticationError("密码必须包含字母。")
    if not any(character.isdigit() for character in password):
        raise AuthenticationError("密码必须包含数字。")


class AuthenticationService:
    def __init__(self, database: Database, settings: Settings):
        self.db = database
        self.settings = settings
        self._failure_lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}
        self._blocked_until: dict[str, float] = {}

    @staticmethod
    def normalize_email(email: str) -> str:
        normalized = email.strip().lower()
        if "@" not in normalized or len(normalized) > 254:
            raise AuthenticationError("请输入有效邮箱地址。")
        return normalized

    def _failure_key(self, email: str, ip_address: str) -> str:
        return f"{ip_address}:{email}"

    def _check_rate_limit(self, key: str) -> None:
        now = time.time()
        with self._failure_lock:
            if self._blocked_until.get(key, 0) > now:
                raise AuthenticationError("登录尝试过于频繁，请十分钟后重试。")
            recent = [stamp for stamp in self._failures.get(key, []) if now - stamp < 300]
            self._failures[key] = recent

    def _register_failure(self, key: str) -> None:
        now = time.time()
        with self._failure_lock:
            recent = [stamp for stamp in self._failures.get(key, []) if now - stamp < 300]
            recent.append(now)
            self._failures[key] = recent
            if len(recent) >= 5:
                self._blocked_until[key] = now + 600

    def _clear_failures(self, key: str) -> None:
        with self._failure_lock:
            self._failures.pop(key, None)
            self._blocked_until.pop(key, None)

    def _new_session(self, user: dict, ip_address: str, user_agent: str) -> SessionResult:
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires = now + timedelta(hours=self.settings.auth_session_hours)
        self.db.create_auth_session(
            {
                "id": str(uuid.uuid4()),
                "user_id": user["id"],
                "token_hash": _digest(token),
                "expires_at": expires.isoformat(),
                "revoked_at": None,
                "user_agent": user_agent[:500] or None,
                "ip_address": ip_address[:120] or None,
                "created_at": now.isoformat(),
                "last_seen_at": now.isoformat(),
            }
        )
        return SessionResult(user=user, token=token, expires_at=expires.isoformat())

    def create_session(self, user: dict, ip_address: str, user_agent: str) -> SessionResult:
        """Create a session after an already verified account operation."""
        return self._new_session(user, ip_address, user_agent)

    def resolve_session(self, token: str) -> dict | None:
        return self.db.get_auth_session(_digest(token)) if token else None

    def login(self, email: str, password: str, ip_address: str, user_agent: str) -> SessionResult:
        normalized = self.normalize_email(email)
        key = self._failure_key(normalized, ip_address)
        self._check_rate_limit(key)
        user = self.db.get_user_by_email(normalized)
        if not user or user.get("status") != "active" or not verify_password(
            password, user.get("password_hash", "")
        ):
            self._register_failure(key)
            raise AuthenticationError("邮箱或密码不正确。")
        self._clear_failures(key)
        self.db.mark_user_login(user["id"])
        return self._new_session(user, ip_address, user_agent)

    def refresh(self, token: str, ip_address: str, user_agent: str) -> SessionResult:
        session = self.resolve_session(token)
        if not session:
            raise AuthenticationError("登录会话已失效，请重新登录。")
        self.db.revoke_auth_session(_digest(token))
        user = self.db.get_user_auth(session["user_id"])
        if not user:
            raise AuthenticationError("登录账号不存在，请联系管理员。")
        return self._new_session(user, ip_address, user_agent)

    def logout(self, token: str) -> None:
        if token:
            self.db.revoke_auth_session(_digest(token))

    def change_password(self, user_id: str, current_password: str, new_password: str) -> None:
        user = self.db.get_user_auth(user_id)
        if not user or not verify_password(current_password, user["password_hash"]):
            raise AuthenticationError("当前密码不正确。")
        if hmac.compare_digest(current_password, new_password):
            raise AuthenticationError("新密码不能与当前密码相同。")
        self.db.set_user_password(user_id, hash_password(new_password), False)

    def create_invitation(
        self,
        tenant_id: str,
        created_by: str,
        email: str,
        display_name: str,
        role: str,
    ) -> tuple[dict, str]:
        normalized = self.normalize_email(email)
        if role not in {"viewer", "editor", "admin"}:
            raise AuthenticationError("用户角色不合法。")
        if self.db.get_user_by_email(normalized):
            raise AuthenticationError("该邮箱已经加入企业。")
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        invitation = {
            "id": str(uuid.uuid4()),
            "tenant_id": tenant_id,
            "email": normalized,
            "display_name": display_name.strip() or normalized.split("@", 1)[0],
            "role": role,
            "token_hash": _digest(token),
            "expires_at": (now + timedelta(hours=self.settings.auth_invitation_hours)).isoformat(),
            "accepted_at": None,
            "created_by": created_by,
            "created_at": now.isoformat(),
        }
        self.db.create_invitation(invitation)
        return invitation, token

    def accept_invitation(
        self,
        token: str,
        password: str,
        display_name: str | None,
        ip_address: str,
        user_agent: str,
    ) -> SessionResult:
        invitation = self.db.get_invitation(_digest(token))
        if not invitation:
            raise AuthenticationError("邀请链接无效或已经过期。")
        user_id = str(uuid.uuid4())
        try:
            user = self.db.create_user_account(
                user_id=user_id,
                tenant_id=invitation["tenant_id"],
                email=invitation["email"],
                display_name=(display_name or invitation["display_name"]).strip(),
                role=invitation["role"],
                password_hash=hash_password(password),
            )
        except sqlite3.IntegrityError as exc:
            raise AuthenticationError("该邮箱已经加入企业。") from exc
        self.db.accept_invitation(invitation["id"])
        self.db.mark_user_login(user_id)
        return self._new_session(user, ip_address, user_agent)

    def seed_account(
        self,
        tenant_id: str,
        email: str,
        display_name: str,
        role: str,
        password: str,
        must_change_password: bool = True,
    ) -> dict:
        existing = self.db.get_user_by_email(email)
        if existing:
            self.db.set_user_password(existing["id"], hash_password(password), must_change_password)
            self.db.update_user_role(existing["id"], tenant_id, role)
            self.db.set_user_status(existing["id"], tenant_id, "active")
            return self.db.get_user(existing["id"]) or existing
        return self.db.create_user_account(
            user_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"devmind-user:{email.lower()}")),
            tenant_id=tenant_id,
            email=email,
            display_name=display_name,
            role=role,
            password_hash=hash_password(password),
            must_change_password=must_change_password,
        )
