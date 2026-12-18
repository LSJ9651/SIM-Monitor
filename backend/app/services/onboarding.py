from __future__ import annotations

import math
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from ..config import Settings
from ..database import Database
from ..errors import AppError, TelecomError
from ..telecom.auth import TelecomAuthSession
from ..telecom.client import TelecomClient
from .accounts import AccountService
from .query import QueryService

_PHONE_RE = re.compile(r"^[0-9]{11}$")
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_SMS_CODE_RE = re.compile(r"^[0-9]{6}$")
_TRACK_NUMBER = r"(?:0|[1-9][0-9]{0,30})(?:\.[0-9]{1,6})?"
_TRACK_MILLISECONDS = r"(?:0|[1-9][0-9]{0,19})"
_TRACK_ITEM = re.compile(rf"({_TRACK_NUMBER})#({_TRACK_NUMBER})#({_TRACK_MILLISECONDS})")
_CHALLENGE_KEYS = (
    "background_img",
    "slider_img",
    "background_width",
    "background_height",
    "slider_width",
    "slider_height",
)


@dataclass
class OnboardingSession:
    session_id: str
    phone: str
    account_id: int | None
    auth: TelecomAuthSession
    expires_at: float
    lock: threading.RLock = field(default_factory=threading.RLock)
    sms_send_attempted: bool = False
    sms_sent: bool = False
    sms_failed: bool = False
    sms_login_succeeded: bool = False
    sms_attempts: int = 0
    password_attempts: int = 0
    device_id: str | None = None


def _valid_track(track: str) -> bool:
    if not isinstance(track, str) or not 1 <= len(track) <= 8192:
        return False
    for item in track.split("%"):
        match = _TRACK_ITEM.fullmatch(item)
        if match is None:
            return False
        horizontal = float(match.group(1))
        vertical = float(match.group(2))
        if not (0 <= horizontal <= 1) or not math.isfinite(vertical):
            return False
    return True


def _challenge_payload(challenge: dict) -> dict:
    payload = {key: challenge.get(key) for key in _CHALLENGE_KEYS}
    for key in ("background_img", "slider_img"):
        value = payload.get(key)
        if not isinstance(value, str) or not value or len(value) > 3_000_000:
            raise TelecomError("INCOMPLETE_CHALLENGE", "电信接口未返回完整的滑块验证数据", category="carrier")
    return payload


class OnboardingService:
    def __init__(
        self,
        db: Database,
        accounts: AccountService,
        query_service: QueryService,
        settings: Settings,
        *,
        auth_factory: Callable[[str], TelecomAuthSession] | None = None,
        client_factory: Callable[[], TelecomClient] | None = None,
        now: Callable[[], float] | None = None,
    ):
        self.db = db
        self.accounts = accounts
        self.query_service = query_service
        self.settings = settings
        self._auth_factory = auth_factory or (lambda phone: TelecomAuthSession(phone))
        self._client_factory = client_factory or (
            lambda: TelecomClient(query_retries=settings.telecom_query_retries)
        )
        self._now = now or time.monotonic
        self._sessions: dict[str, OnboardingSession] = {}
        self._phone_sessions: dict[str, str] = {}
        self._lock = threading.RLock()

    def _purge_expired(self) -> None:
        now = self._now()
        expired = [sid for sid, session in self._sessions.items() if now >= session.expires_at]
        for sid in expired:
            self._remove(sid)

    def _remove(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session is not None and self._phone_sessions.get(session.phone) == session_id:
            self._phone_sessions.pop(session.phone, None)

    def _get(self, session_id: str) -> OnboardingSession:
        if not isinstance(session_id, str) or not _SESSION_ID_RE.fullmatch(session_id):
            raise AppError(400, "INVALID_SESSION", "授权会话无效")
        with self._lock:
            self._purge_expired()
            session = self._sessions.get(session_id)
        if session is None:
            raise AppError(404, "SESSION_EXPIRED", "授权会话已过期，请重新获取滑块")
        return session

    @staticmethod
    def _map_telecom_error(exc: TelecomError) -> AppError:
        status = 502 if exc.category in ("network", "response", "carrier") else 400
        if exc.code == "SLIDER_REJECTED":
            status = 400
        elif exc.code == "SMS_FAILED":
            status = 429
        elif exc.code in ("DEVICE_NOT_TRUSTED", "LOGIN_FAILED", "LOGIN_TOKEN_MISSING"):
            status = 400
        return AppError(status, exc.code, exc.message)

    def create_challenge(self, phone: str, account_id: int | None = None) -> dict:
        phone = str(phone or "").strip()
        if not _PHONE_RE.fullmatch(phone):
            raise AppError(400, "INVALID_PHONE", "请输入 11 位手机号")
        existing = self.accounts.get_account_by_phone(phone)
        if account_id is not None:
            account = self.accounts.get_account_raw(account_id)
            if account.get("deleted_at"):
                raise AppError(409, "ACCOUNT_DELETED", "已删除账户不能重新授权，请先恢复账户")
            if account["phone"] != phone:
                raise AppError(400, "PHONE_MISMATCH", "手机号与账户不一致")
        elif existing is not None:
            if existing.get("deleted_at"):
                raise AppError(
                    409,
                    "ACCOUNT_PHONE_DELETED",
                    "该手机号存在已删除账户，请先恢复账户或永久删除后重新添加",
                )
            raise AppError(409, "ACCOUNT_EXISTS", "该手机号已经添加到 SIM-Monitor，如需更新授权请使用“重新授权”")

        auth = self._auth_factory(phone)
        try:
            challenge = auth.get_challenge()
            payload = _challenge_payload(challenge)
        except TelecomError as exc:
            raise self._map_telecom_error(exc) from exc
        session_id = secrets.token_urlsafe(32)
        now = self._now()
        session = OnboardingSession(
            session_id=session_id,
            phone=phone,
            account_id=account_id,
            auth=auth,
            expires_at=now + self.settings.onboarding_ttl_seconds,
        )
        with self._lock:
            self._purge_expired()
            previous = self._phone_sessions.get(phone)
            if previous:
                self._remove(previous)
            self._sessions[session_id] = session
            self._phone_sessions[phone] = session_id
        return {"session_id": session_id, "challenge": payload}

    def refresh_challenge(self, session_id: str) -> dict:
        session = self._get(session_id)
        with session.lock:
            try:
                challenge = session.auth.get_challenge()
                payload = _challenge_payload(challenge)
            except TelecomError as exc:
                raise self._map_telecom_error(exc) from exc
            if session.sms_failed and not session.sms_sent:
                session.sms_failed = False
                session.sms_send_attempted = False
        return {"challenge": payload}

    def send_sms(
        self,
        session_id: str,
        *,
        distance: float,
        track: str,
        start_time: int,
        end_time: int,
    ) -> dict:
        session = self._get(session_id)
        if (
            isinstance(distance, bool)
            or not isinstance(distance, (int, float))
            or not math.isfinite(distance)
            or not (0 <= distance <= 1)
            or not _valid_track(track)
            or isinstance(start_time, bool)
            or isinstance(end_time, bool)
            or not isinstance(start_time, int)
            or not isinstance(end_time, int)
            or start_time < 0
            or end_time < start_time
        ):
            raise AppError(400, "INVALID_SLIDER_FIELDS", "滑块验证参数无效")
        with session.lock:
            if session.sms_send_attempted:
                raise AppError(409, "SMS_ALREADY_REQUESTED", "本次授权已发送过短信，请勿重复请求")
            if session.sms_failed:
                raise AppError(429, "SMS_REQUEST_FAILED", "短信请求失败，请刷新滑块并重新开始")
            session.sms_send_attempted = True
            try:
                session.auth.send_sms(float(distance), track, start_time, end_time)
            except TelecomError as exc:
                session.sms_send_attempted = False
                session.sms_failed = True
                raise self._map_telecom_error(exc) from exc
            except Exception as exc:
                session.sms_send_attempted = False
                session.sms_failed = True
                raise AppError(502, "SMS_REQUEST_FAILED", "短信请求失败，请稍后重试") from exc
            session.sms_sent = True
        return {"sent": True}

    def verify_sms(self, session_id: str, code: str) -> dict:
        session = self._get(session_id)
        if not isinstance(code, str) or not _SMS_CODE_RE.fullmatch(code.strip()):
            raise AppError(400, "INVALID_SMS_CODE", "请输入六位短信验证码")
        with session.lock:
            if not session.sms_sent or session.sms_login_succeeded:
                raise AppError(409, "SMS_NOT_READY", "当前会话不能提交短信验证码")
            if session.sms_attempts >= 5:
                raise AppError(429, "TOO_MANY_SMS_ATTEMPTS", "短信验证码尝试次数过多，请重新开始授权")
            session.sms_attempts += 1
            try:
                device_id = session.auth.submit_sms(code.strip())
            except TelecomError as exc:
                raise self._map_telecom_error(exc) from exc
            session.device_id = device_id
            session.sms_login_succeeded = True
        return {"sms_verified": True}

    def complete(
        self,
        session_id: str,
        *,
        service_password: str,
        note: str = "",
    ) -> dict:
        session = self._get(session_id)
        if not isinstance(service_password, str) or not 1 <= len(service_password) <= 128:
            raise AppError(400, "INVALID_SERVICE_PASSWORD", "请输入电信服务密码")
        if len(note or "") > 100:
            raise AppError(400, "NOTE_TOO_LONG", "备注不能超过 100 个字符")
        with session.lock:
            if not session.sms_login_succeeded or not session.device_id:
                raise AppError(409, "SMS_NOT_VERIFIED", "请先完成短信验证")
            if session.password_attempts >= 5:
                raise AppError(429, "TOO_MANY_PASSWORD_ATTEMPTS", "服务密码尝试次数过多，请重新开始授权")
            session.password_attempts += 1
            client = self._client_factory()
            try:
                result = client.authenticate_device(session.phone, service_password, session.device_id)
            except TelecomError as exc:
                raise self._map_telecom_error(exc) from exc
            try:
                account_id = self.accounts.save_new_account(
                    phone=session.phone,
                    note=note or "",
                    password=service_password,
                    device_id=session.device_id,
                    login_info=result["login_info"],
                    account_id=session.account_id,
                )
            except AppError:
                raise
            self.db.execute(
                "UPDATE notification_events SET active = 0, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE account_id = ? AND event_type = 'auth_invalid'",
                (account_id,),
            )
            with self._lock:
                self._remove(session_id)
        initial_query = self.query_service.query_account(account_id, trigger_type="initial")
        return {
            "account": self.accounts.get_account(account_id),
            "initial_query": initial_query,
        }

    def cancel(self, session_id: str) -> None:
        if isinstance(session_id, str) and _SESSION_ID_RE.fullmatch(session_id):
            with self._lock:
                self._remove(session_id)

    def cleanup(self) -> None:
        with self._lock:
            self._purge_expired()
