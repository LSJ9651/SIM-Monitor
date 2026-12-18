from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import sqlite3

import pytest

from app.config import is_valid_feishu_webhook_url
from app.database import Database
from app.errors import AppError
from app.logging_config import SensitiveDataFilter
from app.services.notifications import NotificationDeliveryError, NotificationService
import app.services.notifications as notifications_module
from tests.helpers import setup_admin, write_headers

FEISHU_URL = "https://open.feishu.cn/open-apis/bot/v2/hook/test-token-123"


def _configure(settings, *, url=FEISHU_URL, secret=""):
    settings.feishu_webhook_url = url
    settings.feishu_webhook_secret = secret


def _settings_payload(channel: str = "feishu", enabled: bool = True) -> dict:
    return {
        "enabled": enabled,
        "channel": channel,
        "email_to": "owner@example.com",
        "telegram_chat_id": "",
        "notify_on_schedule": True,
        "notify_on_anomaly": True,
        "low_balance_yuan": 10,
        "low_flow_mb": 100,
        "consecutive_failure_threshold": 3,
        "fields": ["phone", "balance", "common_remaining_total"],
    }


def test_feishu_webhook_url_validation():
    assert is_valid_feishu_webhook_url(FEISHU_URL) is True
    assert is_valid_feishu_webhook_url(FEISHU_URL + "?debug=1") is False
    assert is_valid_feishu_webhook_url("http://open.feishu.cn/open-apis/bot/v2/hook/token") is False
    assert is_valid_feishu_webhook_url("https://open.feishu.cn/open-apis/bot/hook/token") is False
    assert is_valid_feishu_webhook_url("https://open.feishu.cn/open-apis/bot/v2/hook/") is False
    assert is_valid_feishu_webhook_url("") is False


def test_feishu_readiness_and_settings(db, settings):
    _configure(settings)
    service = NotificationService(db, settings)
    assert service.get_settings()["readiness"]["feishu"] is True

    saved = service.update_settings(_settings_payload())
    assert saved["channel"] == "feishu"
    assert saved["readiness"]["feishu"] is True
    assert db.scalar("SELECT channel FROM notification_settings WHERE id = 1") == "feishu"

    _configure(settings, url="")
    assert service.get_settings()["readiness"]["feishu"] is False


def test_feishu_payload_and_official_signature(monkeypatch, db, settings):
    _configure(settings, secret="demo-secret")
    calls = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"code": 0, "msg": "success", "data": {}}

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            calls.append((url, json, self.kwargs))
            return FakeResponse()

    monkeypatch.setattr(notifications_module.httpx, "Client", FakeClient)
    monkeypatch.setattr(notifications_module.time, "time", lambda: 1599360473.9)
    service = NotificationService(db, settings)
    service._send_feishu("[SIM-Monitor] 测试通知", "正文内容")

    assert len(calls) == 1
    url, payload, kwargs = calls[0]
    assert url == FEISHU_URL
    assert kwargs["follow_redirects"] is False
    assert kwargs["timeout"] == 15.0
    assert payload["msg_type"] == "text"
    assert payload["content"] == {"text": "[SIM-Monitor] 测试通知\n\n正文内容"}
    assert payload["timestamp"] == "1599360473"
    string_to_sign = "1599360473\ndemo-secret"
    expected_sign = base64.b64encode(
        hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    ).decode("ascii")
    assert payload["sign"] == expected_sign


def test_feishu_without_secret_has_no_signature(monkeypatch, db, settings):
    _configure(settings, secret="")
    calls = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"StatusCode": 0, "StatusMessage": "success"}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            calls.append(json)
            return FakeResponse()

    monkeypatch.setattr(notifications_module.httpx, "Client", FakeClient)
    NotificationService(db, settings)._send_feishu("标题", "内容")
    assert calls
    assert "timestamp" not in calls[0]
    assert "sign" not in calls[0]


@pytest.mark.parametrize(
    ("status_code", "payload", "expected_message"),
    [
        (200, {"code": 19021, "msg": "sign match fail"}, "FEISHU_WEBHOOK_SECRET"),
        (200, {"code": 19001, "msg": "bad request"}, "Webhook 配置"),
        (500, {"code": 0}, "Webhook 配置"),
        (200, [], "异常响应"),
    ],
)
def test_feishu_error_mapping_does_not_leak_secret(
    monkeypatch, db, settings, status_code, payload, expected_message
):
    _configure(settings, secret="super-secret-value")

    class FakeResponse:
        def __init__(self):
            self.status_code = status_code

        def json(self):
            return payload

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            return FakeResponse()

    monkeypatch.setattr(notifications_module.httpx, "Client", FakeClient)
    service = NotificationService(db, settings)
    with pytest.raises(NotificationDeliveryError) as exc:
        service._send_feishu("标题", "正文")
    assert expected_message in str(exc.value)
    assert "test-token-123" not in str(exc.value)
    assert "super-secret-value" not in str(exc.value)


def test_feishu_send_regular_logs_failure_without_url(monkeypatch, db, settings):
    _configure(settings, secret="super-secret-value")
    calls = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"code": 19001, "msg": "bad request"}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            calls.append(url)
            return FakeResponse()

    monkeypatch.setattr(notifications_module.httpx, "Client", FakeClient)
    service = NotificationService(db, settings)
    service.update_settings(_settings_payload())
    sent, error = service.send_regular(
        subject="[SIM-Monitor] 测试", body="正文", event_type="test"
    )
    assert sent is False
    assert "Webhook 配置" in (error or "")
    assert len(calls) == 2
    log = service.list_logs()[0]
    assert log["channel"] == "feishu"
    assert log["status"] == "failed"
    assert "test-token-123" not in (log["error_message"] or "")
    assert "super-secret-value" not in (log["error_message"] or "")


def test_feishu_send_test_success(monkeypatch, db, settings):
    _configure(settings, secret="demo-secret")
    calls = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"code": 0, "msg": "success", "data": {}}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            calls.append((url, json))
            return FakeResponse()

    monkeypatch.setattr(notifications_module.httpx, "Client", FakeClient)
    service = NotificationService(db, settings)
    service.update_settings(_settings_payload(enabled=False))
    result = service.send_test()
    assert result == {"sent": True, "channel": "feishu"}
    assert len(calls) == 1
    message_text = calls[0][1]["content"]["text"]
    assert message_text.startswith("[SIM-Monitor] 测试通知\n\n")
    assert message_text.count("SIM-Monitor") == 1
    assert "如果你收到这条消息" in message_text
    log = service.list_logs()[0]
    assert log["channel"] == "feishu"
    assert log["event_type"] == "test"
    assert log["status"] == "sent"


def test_v1_notification_settings_migration_preserves_values(settings):
    db_path = settings.data_dir / "migration-v1.sqlite3"
    old_ddl = """
    CREATE TABLE notification_settings (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
        channel TEXT NOT NULL DEFAULT 'none' CHECK (channel IN ('none', 'email', 'telegram')),
        email_to TEXT NOT NULL DEFAULT '',
        telegram_chat_id TEXT NOT NULL DEFAULT '',
        notify_on_schedule INTEGER NOT NULL DEFAULT 1 CHECK (notify_on_schedule IN (0, 1)),
        notify_on_anomaly INTEGER NOT NULL DEFAULT 1 CHECK (notify_on_anomaly IN (0, 1)),
        low_balance_cents INTEGER NOT NULL DEFAULT 1000,
        low_flow_mb INTEGER NOT NULL DEFAULT 1024,
        consecutive_failure_threshold INTEGER NOT NULL DEFAULT 3,
        fields_json TEXT NOT NULL DEFAULT '["phone","balance"]',
        updated_at TEXT NOT NULL
    );
    INSERT INTO notification_settings(
        id, enabled, channel, email_to, telegram_chat_id,
        low_balance_cents, low_flow_mb, consecutive_failure_threshold, fields_json, updated_at
    ) VALUES (
        1, 1, 'email', 'owner@example.com', '12345',
        2500, 512, 4, '["phone","balance"]', '2026-01-01T00:00:00Z'
    );
    """
    with sqlite3.connect(str(db_path)) as conn:
        conn.executescript(old_ddl)
    db = Database(db_path)
    db.initialize()
    ddl = db.scalar(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'notification_settings'"
    )
    assert "'feishu'" in (ddl or "")
    row = dict(db.fetchone("SELECT * FROM notification_settings WHERE id = 1"))
    assert row["enabled"] == 1
    assert row["channel"] == "email"
    assert row["email_to"] == "owner@example.com"
    assert row["telegram_chat_id"] == "12345"
    assert row["low_balance_cents"] == 2500
    assert row["low_flow_mb"] == 512
    assert row["consecutive_failure_threshold"] == 4
    assert row["fields_json"] == '["phone","balance"]'
    assert row["notify_on_manual"] == 0
    versions = [item["version"] for item in db.fetchall("SELECT version FROM schema_migrations")]
    assert 2 in versions
    assert 3 in versions
    db.execute("UPDATE notification_settings SET channel = 'feishu' WHERE id = 1")
    assert db.scalar("SELECT channel FROM notification_settings WHERE id = 1") == "feishu"


def test_feishu_channel_api(client):
    csrf = setup_admin(client)
    initial = client.get("/api/notifications/settings").json()
    assert initial["readiness"]["feishu"] is False

    saved = client.put(
        "/api/notifications/settings",
        json=_settings_payload(enabled=False),
        headers=write_headers(csrf),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["channel"] == "feishu"
    assert client.get("/api/notifications/settings").json()["channel"] == "feishu"

    failed = client.post("/api/notifications/test", headers=write_headers(csrf))
    assert failed.status_code == 502
    assert "FEISHU_WEBHOOK_URL" in failed.json()["error"]["message"]


def test_feishu_webhook_redacted_from_logs():
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        f"posting to {FEISHU_URL}",
        (),
        None,
    )
    SensitiveDataFilter().filter(record)
    message = record.getMessage()
    assert "test-token-123" not in message
    assert "open-apis/bot/v2/hook/[REDACTED]" in message

def test_v2_notification_settings_migration_adds_manual_switch(settings):
    db_path = settings.data_dir / "migration-v2.sqlite3"
    old_ddl = """
    CREATE TABLE notification_settings (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
        channel TEXT NOT NULL DEFAULT 'none' CHECK (channel IN ('none', 'email', 'telegram', 'feishu')),
        email_to TEXT NOT NULL DEFAULT '',
        telegram_chat_id TEXT NOT NULL DEFAULT '',
        notify_on_schedule INTEGER NOT NULL DEFAULT 1 CHECK (notify_on_schedule IN (0, 1)),
        notify_on_anomaly INTEGER NOT NULL DEFAULT 1 CHECK (notify_on_anomaly IN (0, 1)),
        low_balance_cents INTEGER NOT NULL DEFAULT 1000,
        low_flow_mb INTEGER NOT NULL DEFAULT 1024,
        consecutive_failure_threshold INTEGER NOT NULL DEFAULT 3,
        fields_json TEXT NOT NULL DEFAULT '["phone","balance"]',
        updated_at TEXT NOT NULL
    );
    INSERT INTO notification_settings(
        id, enabled, channel, email_to, telegram_chat_id,
        notify_on_schedule, notify_on_anomaly, low_balance_cents,
        low_flow_mb, consecutive_failure_threshold, fields_json, updated_at
    ) VALUES (
        1, 1, 'feishu', 'owner@example.com', '12345',
        0, 1, 2500, 512, 4, '["phone","balance"]', '2026-01-01T00:00:00Z'
    );
    """
    with sqlite3.connect(str(db_path)) as conn:
        conn.executescript(old_ddl)
    db = Database(db_path)
    db.initialize()
    columns = {
        item["name"]
        for item in db.fetchall("PRAGMA table_info(notification_settings)")
    }
    assert "notify_on_manual" in columns
    row = dict(db.fetchone("SELECT * FROM notification_settings WHERE id = 1"))
    assert row["enabled"] == 1
    assert row["channel"] == "feishu"
    assert row["notify_on_schedule"] == 0
    assert row["notify_on_anomaly"] == 1
    assert row["notify_on_manual"] == 0
    assert row["low_balance_cents"] == 2500
    assert row["fields_json"] == '["phone","balance"]'
