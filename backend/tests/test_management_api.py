from __future__ import annotations

import time

from tests.helpers import PHONE, complete_onboarding, setup_admin, write_headers


def _wait_for_history(client, account_id, expected_min=2, timeout=5.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/history?account_id={account_id}&limit=50").json()
        if last["total"] >= expected_min and last["items"][0]["status"] != "running":
            return last
        time.sleep(0.05)
    raise AssertionError(f"history not ready: {last}")


def test_history_and_trends_api(client):
    csrf = setup_admin(client)
    _, result = complete_onboarding(client, csrf)
    account_id = result["account"]["id"]
    manual = client.post(
        f"/api/accounts/{account_id}/query", headers=write_headers(csrf)
    )
    assert manual.status_code == 202
    history = _wait_for_history(client, account_id)
    assert history["items"][0]["status"] == "success"
    assert history["items"][0]["balance_cents"] == 2490

    detail = client.get(f"/api/history/{history['items'][0]['id']}").json()
    assert detail["summary"]["balance_yuan"] == 24.9
    assert len(detail["packages"]) == 1

    trends = client.get(f"/api/history/trends?account_id={account_id}&limit=100").json()
    assert len(trends["items"]) >= 2
    assert trends["items"][0]["started_at"] <= trends["items"][-1]["started_at"]
    limited = client.get(f"/api/history/trends?account_id={account_id}&limit=1").json()
    assert len(limited["items"]) == 1
    assert limited["items"][0]["id"] == history["items"][0]["id"]

    bad_date = client.get(f"/api/history?start=bad-date")
    assert bad_date.status_code == 400
    assert bad_date.json()["error"]["code"] == "INVALID_START_TIME"


def test_scheduler_api_update_run_now_and_runs(client):
    csrf = setup_admin(client)
    _, result = complete_onboarding(client, csrf)
    initial = client.get("/api/scheduler").json()
    assert initial["schedule"]["enabled"] is False
    assert initial["timezone"] == "Asia/Shanghai"

    invalid = client.put(
        "/api/scheduler",
        json={
            "enabled": True,
            "mode": "invalid",
            "interval_minutes": 60,
            "daily_times": ["08:00"],
        },
        headers=write_headers(csrf),
    )
    assert invalid.status_code == 400

    updated = client.put(
        "/api/scheduler",
        json={
            "enabled": True,
            "mode": "daily",
            "interval_minutes": 120,
            "daily_times": ["08:00", "20:00"],
        },
        headers=write_headers(csrf),
    )
    assert updated.status_code == 200
    assert updated.json()["schedule"]["daily_times"] == ["08:00", "20:00"]
    assert updated.json()["next_run_at"] is not None

    run_now = client.post("/api/scheduler/run-now", headers=write_headers(csrf))
    assert run_now.status_code == 202
    run_id = run_now.json()["run_id"]
    deadline = time.time() + 5
    run = None
    while time.time() < deadline:
        runs = client.get("/api/scheduler/runs?limit=20").json()["items"]
        run = next((item for item in runs if item["id"] == run_id), None)
        if run and run["status"] != "running":
            break
        time.sleep(0.05)
    assert run is not None
    assert run["status"] == "success"
    assert run["total_accounts"] == 1
    assert run["success_accounts"] == 1

    account_id = result["account"]["id"]
    account = client.get(f"/api/accounts/{account_id}").json()
    assert account["query_status"] == "success"


def test_notifications_api_settings_test_and_logs(client, app):
    csrf = setup_admin(client)
    settings_response = client.get("/api/notifications/settings").json()
    assert settings_response["channel"] == "none"
    assert settings_response["notify_on_manual"] is False
    assert "phone" in settings_response["available_fields"]
    assert "flow_used_total" in settings_response["available_fields"]
    assert "flow_total" not in settings_response["available_fields"]

    invalid = client.put(
        "/api/notifications/settings",
        json={
            "enabled": True,
            "channel": "email",
            "email_to": "not-an-email",
            "telegram_chat_id": "",
            "notify_on_schedule": True,
            "notify_on_anomaly": True,
            "low_balance_yuan": 10,
            "low_flow_mb": 1024,
            "consecutive_failure_threshold": 3,
            "fields": ["phone", "balance"],
        },
        headers=write_headers(csrf),
    )
    assert invalid.status_code == 400

    saved = client.put(
        "/api/notifications/settings",
        json={
            "enabled": True,
            "channel": "email",
            "email_to": "owner@example.com",
            "telegram_chat_id": "",
            "notify_on_schedule": True,
            "notify_on_anomaly": True,
            "notify_on_manual": True,
            "low_balance_yuan": 20,
            "low_flow_mb": 500,
            "consecutive_failure_threshold": 2,
            "fields": ["phone", "balance", "common_remaining_total"],
        },
        headers=write_headers(csrf),
    )
    assert saved.status_code == 200
    assert saved.json()["low_balance_cents"] == 2000
    assert saved.json()["notify_on_manual"] is True

    failed_test = client.post("/api/notifications/test", headers=write_headers(csrf))
    assert failed_test.status_code == 502
    logs = client.get("/api/notifications/logs").json()["items"]
    assert logs[0]["event_type"] == "test"
    assert logs[0]["status"] == "failed"

    app.state.container.notifications._deliver_once = (
        lambda channel, target, subject, body: None
    )
    successful_test = client.post("/api/notifications/test", headers=write_headers(csrf))
    assert successful_test.status_code == 200
    assert successful_test.json()["sent"] is True
    events = client.get("/api/notifications/events").json()["items"]
    assert isinstance(events, list)


def test_system_status_settings_backups_download_and_restore(client):
    csrf = setup_admin(client)
    _, result = complete_onboarding(client, csrf)
    status = client.get("/api/system/status").json()
    assert status["version"] == "1.0.0"
    assert status["timezone"] == "Asia/Shanghai"
    assert status["retention_days"] == 365
    assert "smtp_password" not in str(status).lower()
    assert "telegram_bot_token" not in str(status).lower()

    updated = client.put(
        "/api/system/settings",
        json={"retention_days": 90},
        headers=write_headers(csrf),
    )
    assert updated.status_code == 200
    assert updated.json()["retention_days"] == 90

    created = client.post("/api/system/backups", headers=write_headers(csrf))
    assert created.status_code == 200
    backup = created.json()
    listed = client.get("/api/system/backups").json()["items"]
    assert any(item["name"] == backup["name"] for item in listed)

    download = client.get(f"/api/system/backups/{backup['name']}")
    assert download.status_code == 200
    assert download.content.startswith(b"SQLite format 3")

    no_confirm = client.post(
        f"/api/system/backups/{backup['name']}/restore",
        json={"confirm": False},
        headers=write_headers(csrf),
    )
    assert no_confirm.status_code == 400

    restore = client.post(
        f"/api/system/backups/{backup['name']}/restore",
        json={"confirm": True},
        headers=write_headers(csrf),
    )
    assert restore.status_code == 200, restore.text
    assert restore.json()["restored"] is True
    # Restoring clears the current browser session.
    assert client.get("/api/auth/session").status_code == 401

    logs = client.get("/api/system/logs")
    assert logs.status_code == 401


def test_unknown_api_route_returns_json_404(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
