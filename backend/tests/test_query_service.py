from __future__ import annotations

import json

from app.crypto import CredentialCipher
from app.services.accounts import AccountService
from app.services.notifications import NotificationService
from app.services.query import QueryService
from app.telecom.client import TelecomClient
from tests.helpers import (
    DEVICE_ID,
    NEW_TOKEN,
    PHONE,
    TOKEN,
    FakeTelecomClient,
    flux_response,
    important_response,
    login_success_response,
    sample_flow_response_with_invalid_package,
    token_expired_response,
)


def build_services(db, settings, client: FakeTelecomClient):
    cipher = CredentialCipher(settings.encryption_key)
    accounts = AccountService(db, cipher, settings)
    notifications = NotificationService(db, settings)
    query = QueryService(
        db, accounts, notifications, settings, client_factory=lambda: client
    )
    account_id = accounts.save_new_account(
        phone=PHONE,
        note="主卡",
        password="123456",
        device_id=DEVICE_ID,
        login_info={
            "phonenum": PHONE,
            "password": "123456",
            "token": TOKEN,
            "provinceCode": "600101",
            "cityCode": "8441900",
        },
    )
    return cipher, accounts, notifications, query, account_id


def test_query_success_saves_history_packages_and_encrypted_credentials(db, settings):
    client = FakeTelecomClient()
    cipher, accounts, _, query, account_id = build_services(db, settings, client)
    outcome = query.query_account(account_id, "manual")
    assert outcome["status"] == "success"
    assert outcome["summary"]["balance_cents"] == 2490
    assert outcome["summary"]["flow_total_kb"] == 409600
    assert outcome["summary"]["package_count"] == 1
    assert len(outcome["packages"]) == 1
    assert outcome["relogin_attempted"] is False

    account = accounts.get_account(account_id)
    assert account["query_status"] == "success"
    assert account["auth_status"] == "normal"
    assert account["latest_balance_cents"] == 2490
    assert account["latest_flow_total_kb"] == 409600
    assert account["latest_flow_remaining_kb"] == 409600
    assert account["latest_package_count"] == 1
    assert account["latest_summary"]["balance_yuan"] == 24.9

    history = accounts.get_history_detail(outcome["history_id"])
    assert history["status"] == "success"
    assert history["balance_cents"] == 2490
    assert history["package_count"] == 1
    assert len(history["packages"]) == 1
    assert history["packages"][0]["title"] == "国内通用流量"

    raw_credential = db.fetchone("SELECT * FROM credentials WHERE account_id = ?", (account_id,))
    for column in ("password_enc", "device_id_enc", "token_enc", "login_info_enc"):
        assert raw_credential[column]
        assert "123456" not in raw_credential[column]
        assert DEVICE_ID not in raw_credential[column]
        assert TOKEN not in raw_credential[column]
    assert cipher.decrypt(raw_credential["device_id_enc"]) == DEVICE_ID
    assert cipher.decrypt(raw_credential["token_enc"]) == TOKEN


def test_token_x201_triggers_relogin_and_retry(db, settings):
    client = FakeTelecomClient()
    client.important_responses.extend([token_expired_response(), important_response(balance="88.00")])
    client.flux_responses.append(flux_response())
    client.login_responses.append(login_success_response(token=NEW_TOKEN))
    _, accounts, _, query, account_id = build_services(db, settings, client)

    outcome = query.query_account(account_id, "manual")
    assert outcome["status"] == "success"
    assert outcome["relogin_attempted"] is True
    assert outcome["relogin_succeeded"] is True
    assert outcome["summary"]["balance_cents"] == 8800
    assert [call["method"] for call in client.calls] == [
        "important",
        "authenticate_device",
        "important",
        "flux_package",
    ]
    assert client.calls[0]["token"] == TOKEN
    assert client.calls[2]["token"] == NEW_TOKEN
    assert client.calls[3]["token"] == NEW_TOKEN
    credentials = accounts.load_credentials(account_id)
    assert credentials["token"] == NEW_TOKEN


def test_device_3006_marks_auth_invalid_and_preserves_last_success(db, settings):
    client = FakeTelecomClient()
    _, accounts, _, query, account_id = build_services(db, settings, client)
    first = query.query_account(account_id, "initial")
    assert first["status"] == "success"
    assert accounts.get_account(account_id)["latest_balance_cents"] == 2490

    client.important_responses.append(token_expired_response())
    client.login_responses.append(login_success_response(result_code="3006", result_msg="设备未信任"))
    second = query.query_account(account_id, "manual")
    assert second["status"] == "failed"
    assert second["error_code"] == "DEVICE_NOT_TRUSTED"

    account = accounts.get_account(account_id)
    assert account["status"] == "auth_invalid"
    assert account["auth_status"] == "auth_invalid"
    assert account["query_status"] == "failed"
    assert account["latest_balance_cents"] == 2490
    assert account["consecutive_failures"] == 1
    detail = accounts.get_history_detail(second["history_id"])
    assert detail["status"] == "failed"
    assert detail["error_code"] == "DEVICE_NOT_TRUSTED"


def test_parse_failure_does_not_overwrite_last_success(db, settings):
    client = FakeTelecomClient()
    _, accounts, _, query, account_id = build_services(db, settings, client)
    first = query.query_account(account_id, "initial")
    assert first["status"] == "success"
    bad_important = {
        "headerInfos": {"code": "0000"},
        "responseData": {"resultCode": "0000", "data": {"balanceInfo": {}, "flowInfo": {}}},
    }
    client.important_responses.append(bad_important)
    failed = query.query_account(account_id, "manual")
    assert failed["status"] == "failed"
    assert failed["error_code"] == "PARSE_ERROR"
    account = accounts.get_account(account_id)
    assert account["latest_balance_cents"] == 2490
    assert account["latest_flow_total_kb"] == 409600
    assert account["query_status"] == "failed"
    assert account["status"] == "query_error"


def test_package_parse_failure_does_not_overwrite_last_success(db, settings):
    client = FakeTelecomClient()
    _, accounts, _, query, account_id = build_services(db, settings, client)
    first = query.query_account(account_id, "initial")
    assert first["status"] == "success"
    client.flux_responses.append(sample_flow_response_with_invalid_package())
    failed = query.query_account(account_id, "manual")
    assert failed["status"] == "failed"
    assert failed["error_code"] == "PACKAGE_STRUCTURE_INVALID"
    account = accounts.get_account(account_id)
    assert account["latest_balance_cents"] == 2490
    assert account["query_status"] == "failed"


def test_multi_account_failure_does_not_block_other_account(db, settings):
    from app.errors import TelecomError
    from app.services.query import QueryJobManager
    from tests.helpers import important_response

    cipher = CredentialCipher(settings.encryption_key)
    accounts = AccountService(db, cipher, settings)
    notifications = NotificationService(db, settings)
    bad_phone = PHONE
    good_phone = "18900001111"

    def seed(phone):
        return accounts.save_new_account(
            phone=phone,
            note="",
            password="123456",
            device_id=DEVICE_ID,
            login_info={
                "phonenum": phone,
                "password": "123456",
                "token": TOKEN,
                "provinceCode": "600101",
                "cityCode": "8441900",
            },
        )

    bad_id = seed(bad_phone)
    good_id = seed(good_phone)
    order = []

    class SwitchingClient:
        def __init__(self):
            self.phone = ""
            self.token = ""

        def set_login_info(self, login_info):
            self.phone = login_info["phonenum"]
            self.token = login_info["token"]

        def qry_important_data(self, *, token=None):
            order.append(self.phone)
            if self.phone == bad_phone:
                raise TelecomError("NETWORK_ERROR", "连接电信接口失败", category="network", retryable=True)
            return important_response()

        def user_flux_package(self, *, token=None):
            return flux_response()

        @staticmethod
        def is_token_invalid(response):
            return TelecomClient.is_token_invalid(response)

    query = QueryService(
        db, accounts, notifications, settings, client_factory=lambda: SwitchingClient()
    )
    manager = QueryJobManager(query)
    captured = []
    assert manager.submit_all(
        [bad_id, good_id],
        query_trigger="manual",
        run_callback=lambda results: captured.extend(results),
        allow_when_busy=False,
    )
    assert manager.wait_idle(timeout=5)
    try:
        assert [item["status"] for item in captured] == ["failed", "success"]
        assert order == [bad_phone, good_phone]
        assert accounts.get_account(bad_id)["query_status"] == "failed"
        assert accounts.get_account(good_id)["query_status"] == "success"
        assert accounts.get_account(good_id)["latest_balance_cents"] == 2490
    finally:
        manager.shutdown(wait=True)

def test_manual_query_job_pushes_result_only_when_switch_enabled(db, settings):
    from app.services.query import QueryJobManager

    client = FakeTelecomClient()
    _, _, notifications, query, account_id = build_services(db, settings, client)
    delivered = []
    notifications._deliver_once = lambda channel, target, subject, body: delivered.append((subject, body))
    base_settings = {
        "enabled": True,
        "channel": "email",
        "email_to": "owner@example.com",
        "telegram_chat_id": "",
        "notify_on_schedule": False,
        "notify_on_anomaly": False,
        "low_balance_yuan": 0,
        "low_flow_mb": 0,
        "consecutive_failure_threshold": 3,
        "fields": [
            "phone",
            "balance",
            "flow_used_total",
            "common_remaining_total",
            "special_remaining_total",
            "voice_remaining_total",
            "query_status",
        ],
    }
    manager = QueryJobManager(query)
    try:
        notifications.update_settings({**base_settings, "notify_on_manual": False})
        accepted, _ = manager.submit_account(account_id, trigger_type="manual")
        assert accepted is True
        assert manager.wait_idle(timeout=5)
        assert delivered == []

        notifications.update_settings({**base_settings, "notify_on_manual": True})
        accepted, _ = manager.submit_account(account_id, trigger_type="manual")
        assert accepted is True
        assert manager.wait_idle(timeout=5)
        assert [subject for subject, _ in delivered] == ["[SIM-Monitor] 手动查询完成"]
        logs = notifications.list_logs()
        assert logs[0]["event_type"] == "manual_summary"
        assert logs[0]["status"] == "sent"
    finally:
        manager.shutdown(wait=True)
