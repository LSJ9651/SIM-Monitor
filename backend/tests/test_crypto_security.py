from __future__ import annotations

import logging

import pytest

from app.crypto import CredentialCipher, derive_key, mask_phone, redact_text
from app.errors import AppError, ConfigError, CryptoError
from app.logging_config import SensitiveDataFilter
from app.security import AuthService


def test_cipher_roundtrip_and_tamper_detection(settings):
    cipher = CredentialCipher(settings.encryption_key)
    encrypted = cipher.encrypt("sensitive-device-id")
    assert encrypted.startswith("v1:")
    assert "sensitive" not in encrypted
    assert cipher.decrypt(encrypted) == "sensitive-device-id"
    tampered = encrypted[:-2] + ("AA" if not encrypted.endswith("AA") else "BB")
    with pytest.raises(CryptoError):
        cipher.decrypt(tampered)
    with pytest.raises(CryptoError):
        CredentialCipher("another-long-passphrase-value-123456").decrypt(encrypted)


def test_weak_encryption_key_rejected():
    with pytest.raises(ConfigError):
        derive_key("short")
    with pytest.raises(ConfigError):
        derive_key("replace-with-32-byte-base64-key-xxxxxxxx")


def test_redaction_helpers():
    assert mask_phone("15312349651") == "153****9651"
    assert redact_text("phone 15312349651 token abcdef123456", {"token": "abcdef123456"}) == (
        "phone 15312349651 token [REDACTED]"
    )


def test_sensitive_log_filter_redacts_values():
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "phone=15312349651 device=a1b2c3d4e5f60718293a4b5c6d7e8f90 Bearer secret-token password=abc",
        (),
        None,
    )
    SensitiveDataFilter().filter(record)
    message = record.getMessage()
    assert "15312349651" not in message
    assert "153****9651" in message
    assert "a1b2c3d4e5f60718293a4b5c6d7e8f90" not in message
    assert "secret-token" not in message
    assert "password=[REDACTED]" in message


def test_auth_setup_login_csrf_and_password_change(db, settings):
    service = AuthService(db, settings)
    assert service.setup_required() is True
    raw_token, session = service.setup_admin("correct-password")
    assert service.setup_required() is False
    assert service.authenticate(raw_token).csrf_token == session.csrf_token
    with pytest.raises(AppError) as csrf_exc:
        service.validate_csrf(session, "wrong")
    assert csrf_exc.value.code == "CSRF_INVALID"
    service.validate_csrf(session, session.csrf_token)

    # A second setup is rejected.
    with pytest.raises(AppError) as setup_exc:
        service.setup_admin("another-password")
    assert setup_exc.value.status_code == 409

    # Wrong password lockout and reset on success.
    for _ in range(settings.login_max_failures - 1):
        with pytest.raises(AppError) as wrong:
            service.login("wrong-password")
        assert wrong.value.status_code == 401
    with pytest.raises(AppError) as locked:
        service.login("wrong-password")
    assert locked.value.status_code == 429
    db.execute("UPDATE auth_rate_limits SET locked_until = NULL WHERE key = 'admin'")
    login_token, login_session = service.login("correct-password")
    assert service.authenticate(login_token).csrf_token == login_session.csrf_token

    service.change_password("correct-password", "new-password-123")
    assert service.authenticate(login_token) is None
    assert service.authenticate(raw_token) is None
    with pytest.raises(AppError):
        service.login("correct-password")
    new_token, _ = service.login("new-password-123")
    assert service.authenticate(new_token) is not None


def test_expired_session_is_rejected(db, settings):
    service = AuthService(db, settings)
    raw_token, _ = service.setup_admin("correct-password")
    db.execute("UPDATE admin_sessions SET expires_at = '2000-01-01T00:00:00Z'")
    assert service.authenticate(raw_token) is None


def test_sensitive_log_filter_preserves_uvicorn_access_args():
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        (
            "127.0.0.1:1234",
            "GET",
            "/api/accounts?phone=15312349651&device=a1b2c3d4e5f60718293a4b5c6d7e8f90",
            "1.1",
            200,
        ),
        None,
    )
    SensitiveDataFilter().filter(record)
    assert isinstance(record.args, tuple)
    assert len(record.args) == 5
    assert "15312349651" not in record.args[2]
    assert "153****9651" in record.args[2]
    assert "a1b2c3d4e5f60718293a4b5c6d7e8f90" not in record.args[2]
    assert record.getMessage().endswith("200")

def test_auth_accepts_arbitrary_non_empty_password(db, settings):
    service = AuthService(db, settings)
    raw_token, _ = service.setup_admin("1")
    assert service.authenticate(raw_token) is not None
    new_token, _ = service.login("1")
    assert service.authenticate(new_token) is not None
    with pytest.raises(AppError) as empty_error:
        service.change_password("1", "")
    assert empty_error.value.code == "WEAK_PASSWORD"
    assert empty_error.value.status_code == 400