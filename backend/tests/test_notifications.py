from __future__ import annotations

import json

import pytest

from app.errors import AppError
from app.services.notifications import NotificationService
from tests.helpers import PHONE, important_response
from app.telecom.parser import normalize_important_data


def _settings(service, **overrides):
    payload = {
        "enabled": True,
        "channel": "email",
        "email_to": "owner@example.com",
        "telegram_chat_id": "",
        "notify_on_schedule": True,
        "notify_on_anomaly": True,
        "notify_on_manual": False,
        "low_balance_yuan": 30.0,
        "low_flow_mb": 1024,
        "consecutive_failure_threshold": 2,
        "fields": [
            "phone",
            "balance",
            "flow_used_total",
            "common_remaining_total",
            "special_remaining_total",
            "voice_remaining_total",
            "query_time",
        ],
    }
    payload.update(overrides)
    return service.update_settings(payload)


def _summary(balance="24.90", flow_kb=409600):
    response = important_response(balance=balance, flow_kb=flow_kb)
    return normalize_important_data(response["responseData"]["data"])


def test_anomaly_dedup_recovery_and_retrigger(db, settings):
    service = NotificationService(db, settings)
    delivered = []
    service._deliver_once = lambda channel, target, subject, body: delivered.append(subject)
    _settings(service)
    db.execute(
        "INSERT INTO accounts(id, phone, created_at, updated_at) VALUES (1, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
        (PHONE,),
    )
    account = {"id": 1, "phone": PHONE}
    low = _summary(balance="24.90", flow_kb=409600)

    service.handle_query_anomalies(
        account=account, summary=low, error_code=None, consecutive_failures=0, auth_error=False
    )
    assert len(delivered) == 2
    first_count = len(delivered)

    # Persistent anomaly does not spam notifications.
    service.handle_query_anomalies(
        account=account, summary=low, error_code=None, consecutive_failures=0, auth_error=False
    )
    assert len(delivered) == first_count

    # Recovery clears events; a later anomaly may trigger again.
    recovered = _summary(balance="50.00", flow_kb=4096 * 1024 * 10)
    service.handle_query_anomalies(
        account=account, summary=recovered, error_code=None, consecutive_failures=0, auth_error=False
    )
    assert db.scalar("SELECT COUNT(*) FROM notification_events WHERE active = 1") == 0
    service.handle_query_anomalies(
        account=account, summary=low, error_code=None, consecutive_failures=0, auth_error=False
    )
    assert len(delivered) == first_count + 2


def test_consecutive_failure_and_auth_alerts_are_deduplicated(db, settings):
    service = NotificationService(db, settings)
    delivered = []
    service._deliver_once = lambda channel, target, subject, body: delivered.append(subject)
    _settings(service, consecutive_failure_threshold=2)
    db.execute(
        "INSERT INTO accounts(id, phone, created_at, updated_at) VALUES (7, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
        (PHONE,),
    )
    account = {"id": 7, "phone": PHONE}
    service.handle_query_anomalies(
        account=account,
        summary=None,
        error_code="NETWORK_ERROR",
        consecutive_failures=2,
        error_message="连接失败",
        auth_error=False,
    )
    assert delivered == ["[SIM-Monitor] 连续查询失败"]
    service.handle_query_anomalies(
        account=account,
        summary=None,
        error_code="NETWORK_ERROR",
        consecutive_failures=3,
        error_message="连接失败",
        auth_error=False,
    )
    assert len(delivered) == 1

    service.handle_query_anomalies(
        account=account,
        summary=None,
        error_code="DEVICE_NOT_TRUSTED",
        consecutive_failures=4,
        error_message="设备未信任",
        auth_error=True,
    )
    assert delivered[-1] == "[SIM-Monitor] 电信授权失效"
    assert len(delivered) == 2
    assert db.scalar("SELECT COUNT(*) FROM notification_logs WHERE status = 'sent'") == 2


def test_settings_validation_and_test_notification(db, settings):
    service = NotificationService(db, settings)
    with pytest.raises(AppError) as invalid_email:
        service.update_settings({"enabled": True, "channel": "email", "email_to": "bad"})
    assert invalid_email.value.code == "INVALID_EMAIL"
    with pytest.raises(AppError):
        service.send_test()

    service._deliver_once = lambda channel, target, subject, body: None
    service.update_settings(
        {
            "enabled": False,
            "channel": "email",
            "email_to": "owner@example.com",
            "notify_on_schedule": True,
            "notify_on_anomaly": True,
            "low_balance_yuan": 10,
            "low_flow_mb": 100,
            "consecutive_failure_threshold": 3,
            "fields": ["balance", "query_status"],
        }
    )
    result = service.send_test()
    assert result["sent"] is True
    assert result["channel"] == "email"
    logs = service.list_logs()
    assert logs[0]["event_type"] == "test"
    assert logs[0]["status"] == "sent"


def test_scheduled_summary_respects_fields(db, settings):
    service = NotificationService(db, settings)
    cfg = _settings(
        service,
        fields=[
            "phone",
            "balance",
            "flow_used_total",
            "common_remaining_total",
            "special_remaining_total",
            "voice_remaining_total",
            "query_status",
        ],
    )
    summary = _summary()
    text = service.render_scheduled_summary(
        [
            {
                "account": {"id": 1, "phone": PHONE},
                "outcome": {
                    "status": "success",
                    "summary": summary,
                    "packages": [],
                    "finished_at": "2026-12-18T00:00:00Z",
                },
            }
        ],
        cfg,
    )
    assert text == "\n".join(
        [
            f"手机：{PHONE}",
            "余额：24.90 元",
            "已用/总流量：0.0 MB / 400.0 MB",
            "剩余通用流量：400.0 MB / 400.0 MB",
            "剩余专用流量：0.0 MB / 0.0 MB",
            "剩余语音通话：0 分钟 / 0 分钟",
            "状态：成功",
        ]
    )
    assert "SIM-Monitor 定时查询完成" not in text
    assert "；" not in text

def test_manual_summary_respects_manual_switch(db, settings):
    service = NotificationService(db, settings)
    delivered = []
    service._deliver_once = lambda channel, target, subject, body: delivered.append((subject, body))
    base = {
        "notify_on_anomaly": False,
        "notify_on_schedule": False,
        "low_balance_yuan": 0,
        "low_flow_mb": 0,
    }
    account = {"id": 1, "phone": PHONE}
    outcome = {
        "status": "success",
        "summary": _summary(),
        "packages": [],
        "finished_at": "2026-12-18T00:00:00Z",
    }

    full_fields = [
        "phone",
        "balance",
        "flow_used_total",
        "common_remaining_total",
        "special_remaining_total",
        "voice_remaining_total",
        "query_status",
        "query_time",
    ]
    _settings(service, notify_on_manual=False, fields=full_fields, **base)
    sent, _ = service.send_manual_summary([{"account": account, "outcome": outcome}])
    assert sent is False
    assert delivered == []

    _settings(service, notify_on_manual=True, fields=full_fields, **base)
    sent, error = service.send_manual_summary([{"account": account, "outcome": outcome}])
    assert sent is True
    assert error is None
    assert delivered[0][0] == "[SIM-Monitor] 手动查询完成"
    body = delivered[0][1]
    assert "SIM-Monitor 手动查询完成" not in body
    assert f"手机：{PHONE}" in body
    assert "状态：成功" in body
    assert "余额：24.90 元" in body
    assert "；" not in body
    log = service.list_logs()[0]
    assert log["event_type"] == "manual_summary"
    assert log["status"] == "sent"

def test_telegram_message_includes_subject_once(monkeypatch, db, settings):
    from app.services import notifications as notifications_module

    settings.telegram_bot_token = "test-token"
    settings.telegram_chat_id = "12345"
    sent = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"ok": True}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            sent.append((url, json))
            return FakeResponse()

    monkeypatch.setattr(notifications_module.httpx, "Client", FakeClient)
    service = NotificationService(db, settings)
    body = "手机：15312349651\n余额：24.90 元"
    service._deliver_once("telegram", "12345", "[SIM-Monitor] 定时查询完成", body)
    assert sent == [
        (
            "https://api.telegram.org/bottest-token/sendMessage",
            {
                "chat_id": "12345",
                "text": f"[SIM-Monitor] 定时查询完成\n\n{body}",
                "disable_web_page_preview": True,
            },
        )
    ]

def test_default_fields_and_legacy_field_fallback(db, settings):
    service = NotificationService(db, settings)
    cfg = service.get_settings()
    assert cfg["fields"] == [
        "phone",
        "balance",
        "flow_used_total",
        "common_remaining_total",
        "special_remaining_total",
        "voice_remaining_total",
        "query_time",
    ]
    assert "packages_products" not in cfg["fields"]
    assert "query_status" not in cfg["fields"]
    assert cfg["available_fields"] == [
        "phone",
        "balance",
        "flow_used_total",
        "common_remaining_total",
        "special_remaining_total",
        "voice_remaining_total",
        "packages_products",
        "query_status",
        "query_time",
    ]

    db.execute(
        "UPDATE notification_settings SET fields_json = ? WHERE id = 1",
        (json.dumps(["phone", "balance", "flow_remaining", "packages", "query_time"]),),
    )
    assert service.get_settings()["fields"] == cfg["fields"]


def test_split_flow_voice_and_package_products_format(db, settings):
    service = NotificationService(db, settings)
    cfg = _settings(
        service,
        fields=[
            "phone",
            "balance",
            "flow_used_total",
            "common_remaining_total",
            "special_remaining_total",
            "voice_remaining_total",
            "packages_products",
            "query_status",
            "query_time",
        ],
    )
    summary = {
        "balance_cents": 4164,
        "balance_yuan": 41.64,
        "common_used_kb": 109447457,
        "common_balance_kb": 105510623,
        "common_total_kb": 214958080,
        "common_over_kb": 0,
        "special_used_kb": 11510301,
        "special_balance_kb": 19946979,
        "special_total_kb": 31457280,
        "special_over_kb": 0,
        "special_provided": True,
        "voice_balance_minutes": 100,
        "voice_total_minutes": 100,
    }
    packages = [
        {
            "title": "国内通用流量",
            "products": [
                {"title": "20GB流量体验包（24个月）_B"},
                {"title": "30GB流量体验包（24个月）_B"},
                {"title": "30GB流量体验包（24个月）_B"},
                {"title": "星卡升级计划（2024年二季度）"},
            ],
        },
        {
            "title": "专用流量",
            "products": [{"title": "星卡29元（2022版）-星卡29元（2022版）定向流量"}],
        },
        {"title": "", "products": [{"title": "其他产品"}]},
    ]
    result = {
        "account": {"id": 2, "phone": PHONE},
        "outcome": {
            "status": "success",
            "summary": summary,
            "packages": packages,
            "finished_at": "2026-12-18T08:46:25Z",
        },
    }
    text = service.render_scheduled_summary([result], cfg)
    assert text == "\n".join(
        [
            f"手机：{PHONE}",
            "余额：41.64 元",
            "已用/总流量：115.4 GB / 235.0 GB",
            "剩余通用流量：100.6 GB / 205.0 GB",
            "剩余专用流量：19.0 GB / 30.0 GB",
            "剩余语音通话：100 分钟 / 100 分钟",
            "流量包/产品名：国内通用流量（20GB流量体验包（24个月）_B、30GB流量体验包（24个月）_B、星卡升级计划（2024年二季度））；专用流量（星卡29元（2022版）-星卡29元（2022版）定向流量）；其他（其他产品）",
            "状态：成功",
            "查询时间：2026-12-18 16:46:25",
        ]
    )


def test_over_limit_negative_and_missing_special_rendering(db, settings):
    service = NotificationService(db, settings)
    cfg = _settings(
        service,
        fields=["common_remaining_total", "special_remaining_total", "packages_products", "query_status"],
    )
    summary = {
        "common_used_kb": 31 * 1024 * 1024,
        "common_balance_kb": -1024 * 1024,
        "common_total_kb": 30 * 1024 * 1024,
        "common_over_kb": 1024 * 1024,
        "special_used_kb": 12 * 1024 * 1024,
        "special_balance_kb": -2 * 1024 * 1024,
        "special_total_kb": 10 * 1024 * 1024,
        "special_over_kb": 2 * 1024 * 1024,
        "special_provided": False,
        "warnings": ["接口未提供专用流量明细"],
    }
    result = {
        "account": {"id": 1, "phone": PHONE},
        "outcome": {
            "status": "failed",
            "summary": summary,
            "packages": [],
            "error_message": "查询失败",
            "finished_at": "2026-12-18T00:00:00Z",
        },
    }
    text = service.render_scheduled_summary([result], cfg)
    assert "剩余通用流量：-1.0 GB / 30.0 GB" in text
    assert "剩余专用流量：无" in text
    assert "流量包/产品名：暂无数据" in text
    assert "状态：失败" in text

    summary["special_provided"] = True
    summary["warnings"] = []
    text = service.render_scheduled_summary([result], cfg)
    assert "剩余专用流量：-2.0 GB / 10.0 GB" in text
