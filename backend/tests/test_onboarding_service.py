from __future__ import annotations

import pytest

from app.crypto import CredentialCipher
from app.errors import AppError
from app.services.accounts import AccountService
from app.services.notifications import NotificationService
from app.services.onboarding import OnboardingService
from app.services.query import QueryService
from tests.helpers import PHONE, FakeAuthSession, FakeTelecomClient

TRACK = "0.100#0.000#1700000000000%0.250#0.000#1700000000100"


def _build(db, settings):
    cipher = CredentialCipher(settings.encryption_key)
    accounts = AccountService(db, cipher, settings)
    notifications = NotificationService(db, settings)
    query_client = FakeTelecomClient()
    query = QueryService(db, accounts, notifications, settings, client_factory=lambda: query_client)
    onboarding_client = FakeTelecomClient()
    now_value = [1000.0]
    auth_sessions: list[FakeAuthSession] = []

    def auth_factory(phone):
        session = FakeAuthSession(phone)
        auth_sessions.append(session)
        return session

    service = OnboardingService(
        db,
        accounts,
        query,
        settings,
        auth_factory=auth_factory,
        client_factory=lambda: onboarding_client,
        now=lambda: now_value[0],
    )
    return service, now_value, auth_sessions, onboarding_client


def test_onboarding_session_expires(db, settings):
    service, now_value, _, _ = _build(db, settings)
    data = service.create_challenge(PHONE)
    session_id = data["session_id"]
    now_value[0] += settings.onboarding_ttl_seconds + 1
    with pytest.raises(AppError) as exc:
        service.refresh_challenge(session_id)
    assert exc.value.code == "SESSION_EXPIRED"


def test_onboarding_sms_attempts_and_duplicate_send_guards(db, settings):
    service, _, auth_sessions, _ = _build(db, settings)
    session_id = service.create_challenge(PHONE)["session_id"]
    service.send_sms(
        session_id,
        distance=0.25,
        track=TRACK,
        start_time=1700000000000,
        end_time=1700000000100,
    )
    assert len(auth_sessions) == 1
    assert auth_sessions[0].calls[-1][0] == "send_sms"
    with pytest.raises(AppError) as duplicate:
        service.send_sms(
            session_id,
            distance=0.25,
            track=TRACK,
            start_time=1700000000000,
            end_time=1700000000100,
        )
    assert duplicate.value.code == "SMS_ALREADY_REQUESTED"

    for _ in range(5):
        with pytest.raises(AppError) as bad_code:
            service.verify_sms(session_id, "000000")
        assert bad_code.value.code == "SMS_LOGIN_FAILED"
    with pytest.raises(AppError) as too_many:
        service.verify_sms(session_id, "123456")
    assert too_many.value.code == "TOO_MANY_SMS_ATTEMPTS"


def test_refresh_challenge_resets_failed_sms_attempt(db, settings):
    service, _, auth_sessions, _ = _build(db, settings)
    session_id = service.create_challenge(PHONE)["session_id"]
    original_send = auth_sessions[0].send_sms

    def fail_once(*args):
        raise __import__("app.errors", fromlist=["TelecomError"]).TelecomError(
            "SMS_FAILED", "短信发送失败", category="carrier"
        )

    auth_sessions[0].send_sms = fail_once
    with pytest.raises(AppError) as failed:
        service.send_sms(
            session_id,
            distance=0.25,
            track=TRACK,
            start_time=1700000000000,
            end_time=1700000000100,
        )
    assert failed.value.code == "SMS_FAILED"
    service.refresh_challenge(session_id)
    auth_sessions[0].send_sms = original_send
    assert service.send_sms(
        session_id,
        distance=0.25,
        track=TRACK,
        start_time=1700000000000,
        end_time=1700000000100,
    ) == {"sent": True}
