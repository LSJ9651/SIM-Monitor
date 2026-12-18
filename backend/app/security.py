from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

try:
    from argon2.exceptions import InvalidHashError as InvalidHash
except ImportError:  # argon2-cffi < 23.1
    from argon2.exceptions import InvalidHash

from .config import Settings
from .database import Database
from .errors import AppError
from .timeutil import parse_iso, to_iso, utc_now, utc_now_iso

SESSION_COOKIE_NAME = "sim_monitor_session"
CSRF_HEADER_NAME = "X-CSRF-Token"


@dataclass(slots=True)
class SessionInfo:
    id: int
    csrf_token: str
    token_hash: str


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self._hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)

    def setup_required(self) -> bool:
        return self.db.scalar("SELECT COUNT(*) FROM admin") == 0

    def setup_admin(self, password: str, *, user_agent: str = "") -> tuple[str, SessionInfo]:
        self._validate_password(password)
        if not self.setup_required():
            raise AppError(409, "ALREADY_SETUP", "管理员已经完成初始化")
        now = utc_now_iso()
        password_hash = self._hasher.hash(password)
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    "INSERT INTO admin(id, password_hash, created_at, password_changed_at) VALUES (1, ?, ?, ?)",
                    (password_hash, now, now),
                )
        except Exception as exc:
            # A concurrent setup request may have won the race.
            if not self.setup_required():
                raise AppError(409, "ALREADY_SETUP", "管理员已经完成初始化") from exc
            raise
        return self._create_session(user_agent=user_agent)

    def login(self, password: str, *, user_agent: str = "") -> tuple[str, SessionInfo]:
        admin = self.db.fetchone("SELECT password_hash FROM admin WHERE id = 1")
        if admin is None:
            raise AppError(409, "SETUP_REQUIRED", "请先设置管理员密码")
        now = utc_now()
        row = self.db.fetchone("SELECT failed_count, locked_until FROM auth_rate_limits WHERE key = 'admin'")
        if row is not None:
            locked_until = parse_iso(row["locked_until"])
            if locked_until is not None and locked_until > now:
                seconds = max(1, int((locked_until - now).total_seconds()))
                raise AppError(429, "LOGIN_LOCKED", f"登录失败次数过多，请在 {max(1, (seconds + 59) // 60)} 分钟后重试")
        try:
            self._hasher.verify(admin["password_hash"], password)
            if self._hasher.check_needs_rehash(admin["password_hash"]):
                new_hash = self._hasher.hash(password)
                self.db.execute(
                    "UPDATE admin SET password_hash = ?, password_changed_at = ? WHERE id = 1",
                    (new_hash, utc_now_iso()),
                )
        except (VerifyMismatchError, InvalidHash):
            self._record_login_failure()
            raise AppError(401, "INVALID_PASSWORD", "管理员密码错误")
        self.db.execute("DELETE FROM auth_rate_limits WHERE key = 'admin'")
        return self._create_session(user_agent=user_agent)

    def _record_login_failure(self) -> None:
        now = utc_now()
        now_text = to_iso(now)
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT failed_count FROM auth_rate_limits WHERE key = 'admin'"
            ).fetchone()
            count = (row["failed_count"] if row else 0) + 1
            locked_until = None
            if count >= self.settings.login_max_failures:
                locked_until = to_iso(now + timedelta(minutes=self.settings.login_lock_minutes))
            conn.execute(
                """
                INSERT INTO auth_rate_limits(key, failed_count, locked_until, updated_at)
                VALUES ('admin', ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    failed_count = excluded.failed_count,
                    locked_until = excluded.locked_until,
                    updated_at = excluded.updated_at
                """,
                (count, locked_until, now_text),
            )
        if locked_until is not None:
            raise AppError(
                429,
                "LOGIN_LOCKED",
                f"登录失败次数过多，请在 {self.settings.login_lock_minutes} 分钟后重试",
            )

    def _create_session(self, *, user_agent: str = "") -> tuple[str, SessionInfo]:
        self.purge_expired_sessions()
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_token(raw_token)
        csrf_token = secrets.token_urlsafe(32)
        now = utc_now()
        expires = now + timedelta(minutes=self.settings.session_idle_minutes)
        with self.db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO admin_sessions(token_hash, csrf_token, created_at, last_seen_at, expires_at, user_agent)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (token_hash, csrf_token, to_iso(now), to_iso(now), to_iso(expires), user_agent[:300]),
            )
            session_id = int(cursor.lastrowid)
        return raw_token, SessionInfo(id=session_id, csrf_token=csrf_token, token_hash=token_hash)

    def authenticate(self, raw_token: str | None) -> SessionInfo | None:
        if not raw_token:
            return None
        token_hash = _hash_token(raw_token)
        now = utc_now()
        row = self.db.fetchone(
            "SELECT id, csrf_token, expires_at FROM admin_sessions WHERE token_hash = ?",
            (token_hash,),
        )
        if row is None:
            return None
        expires = parse_iso(row["expires_at"])
        if expires is None or expires <= now:
            self.db.execute("DELETE FROM admin_sessions WHERE id = ?", (row["id"],))
            return None
        new_expiry = now + timedelta(minutes=self.settings.session_idle_minutes)
        self.db.execute(
            "UPDATE admin_sessions SET last_seen_at = ?, expires_at = ? WHERE id = ?",
            (to_iso(now), to_iso(new_expiry), row["id"]),
        )
        return SessionInfo(id=int(row["id"]), csrf_token=row["csrf_token"], token_hash=token_hash)

    def purge_expired_sessions(self) -> None:
        self.db.execute("DELETE FROM admin_sessions WHERE expires_at <= ?", (to_iso(utc_now()),))

    def validate_csrf(self, session: SessionInfo, candidate: str | None) -> None:
        if not candidate or not hmac.compare_digest(candidate.encode("utf-8"), session.csrf_token.encode("utf-8")):
            raise AppError(403, "CSRF_INVALID", "请求校验失败，请刷新页面后重试")

    def logout(self, raw_token: str | None) -> None:
        if raw_token:
            self.db.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (_hash_token(raw_token),))

    def change_password(self, current_password: str, new_password: str) -> None:
        self._validate_password(new_password)
        admin = self.db.fetchone("SELECT password_hash FROM admin WHERE id = 1")
        if admin is None:
            raise AppError(409, "SETUP_REQUIRED", "管理员尚未初始化")
        try:
            self._hasher.verify(admin["password_hash"], current_password)
        except (VerifyMismatchError, InvalidHash):
            raise AppError(400, "CURRENT_PASSWORD_INVALID", "当前密码不正确")
        new_hash = self._hasher.hash(new_password)
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE admin SET password_hash = ?, password_changed_at = ? WHERE id = 1",
                (new_hash, now),
            )
            conn.execute("DELETE FROM admin_sessions")
            conn.execute("DELETE FROM auth_rate_limits WHERE key = 'admin'")

    def reset_password(self, new_password: str) -> None:
        self._validate_password(new_password)
        new_hash = self._hasher.hash(new_password)
        now = utc_now_iso()
        with self.db.transaction() as conn:
            existing = conn.execute("SELECT id FROM admin WHERE id = 1").fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO admin(id, password_hash, created_at, password_changed_at) VALUES (1, ?, ?, ?)",
                    (new_hash, now, now),
                )
            else:
                conn.execute(
                    "UPDATE admin SET password_hash = ?, password_changed_at = ? WHERE id = 1",
                    (new_hash, now),
                )
            conn.execute("DELETE FROM admin_sessions")
            conn.execute("DELETE FROM auth_rate_limits WHERE key = 'admin'")

    def create_new_session(self, *, user_agent: str = "") -> tuple[str, SessionInfo]:
        return self._create_session(user_agent=user_agent)

    @staticmethod
    def _validate_password(password: str) -> None:
        if not isinstance(password, str) or len(password) < 1:
            raise AppError(400, "WEAK_PASSWORD", "管理员密码不能为空")
        if len(password) > 128:
            raise AppError(400, "PASSWORD_TOO_LONG", "管理员密码不能超过 128 个字符")
