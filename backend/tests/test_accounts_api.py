from __future__ import annotations

import json
import time

from tests.helpers import DEVICE_ID, PHONE, TOKEN, setup_admin, write_headers

VALID_TRACK = "0.100#0.000#1700000000000%0.250#0.000#1700000000100"


def _complete_onboarding(client, csrf, *, phone=PHONE, note="主卡", password="123456"):
    response = client.post(
        "/api/onboarding/challenge",
        json={"phone": phone},
        headers=write_headers(csrf),
    )
    assert response.status_code == 200, response.text
    challenge_data = response.json()
    session_id = challenge_data["session_id"]
    assert "phone" not in json.dumps(challenge_data)
    assert set(challenge_data["challenge"]) == {
        "background_img",
        "slider_img",
        "background_width",
        "background_height",
        "slider_width",
        "slider_height",
    }

    send = client.post(
        f"/api/onboarding/{session_id}/send-sms",
        json={
            "distance": 0.25,
            "track": VALID_TRACK,
            "start_time": 1700000000000,
            "end_time": 1700000000100,
        },
        headers=write_headers(csrf),
    )
    assert send.status_code == 200, send.text
    assert send.json() == {"sent": True}

    verify = client.post(
        f"/api/onboarding/{session_id}/verify-sms",
        json={"code": "123456"},
        headers=write_headers(csrf),
    )
    assert verify.status_code == 200, verify.text
    assert verify.json() == {"sms_verified": True}
    assert DEVICE_ID not in verify.text

    complete = client.post(
        f"/api/onboarding/{session_id}/complete",
        json={"service_password": password, "note": note},
        headers=write_headers(csrf),
    )
    assert complete.status_code == 200, complete.text
    assert DEVICE_ID not in complete.text
    assert TOKEN not in complete.text
    assert password not in complete.text
    return session_id, complete.json()


def _wait_account(client, account_id, expected_status="success", timeout=5.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/accounts/{account_id}").json()
        if last.get("query_status") == expected_status and not last.get("status") == "disabled":
            # A manual query may still be queued; require query_history count externally when needed.
            return last
        time.sleep(0.05)
    raise AssertionError(f"account did not reach {expected_status}: {last}")


def test_full_onboarding_creates_account_and_initial_real_query_shape(client, runtime, db):
    csrf = setup_admin(client)
    session_id, result = _complete_onboarding(client, csrf)
    account = result["account"]
    initial = result["initial_query"]
    assert account["phone"] == PHONE
    assert account["note"] == "主卡"
    assert account["status"] == "normal"
    assert account["query_status"] == "success"
    assert account["latest_balance_cents"] == 2490
    assert account["latest_flow_total_kb"] == 409600
    assert initial["status"] == "success"
    assert initial["relogin_attempted"] is False
    assert len(initial["packages"]) == 1

    raw_credentials = db.fetchone(
        "SELECT * FROM credentials WHERE account_id = ?", (account["id"],)
    )
    assert raw_credentials is not None
    for secret in (DEVICE_ID, TOKEN, "123456"):
        for column in ("password_enc", "device_id_enc", "token_enc", "login_info_enc"):
            assert secret not in (raw_credentials[column] or "")

    # Session is consumed after completion.
    retry = client.post(
        f"/api/onboarding/{session_id}/complete",
        json={"service_password": "123456"},
        headers=write_headers(csrf),
    )
    assert retry.status_code == 404

    accounts = client.get("/api/accounts").json()["items"]
    assert len(accounts) == 1
    dashboard = client.get("/api/dashboard").json()
    assert dashboard["stats"]["total_accounts"] == 1
    assert dashboard["stats"]["total_balance_cents"] == 2490
    assert dashboard["accounts"][0]["latest_flow_remaining_mb"] == 400.0


def test_onboarding_validation_and_duplicate_guards(client, runtime):
    csrf = setup_admin(client)
    bad_phone = client.post(
        "/api/onboarding/challenge", json={"phone": "123"}, headers=write_headers(csrf)
    )
    assert bad_phone.status_code == 400

    challenge = client.post(
        "/api/onboarding/challenge", json={"phone": PHONE}, headers=write_headers(csrf)
    )
    assert challenge.status_code == 200
    session_id = challenge.json()["session_id"]

    no_csrf = client.post(f"/api/onboarding/{session_id}/send-sms", json={})
    assert no_csrf.status_code == 403

    invalid_slider = client.post(
        f"/api/onboarding/{session_id}/send-sms",
        json={
            "distance": 0.2,
            "track": "invalid-track",
            "start_time": 1,
            "end_time": 2,
        },
        headers=write_headers(csrf),
    )
    assert invalid_slider.status_code == 400
    assert runtime.auth_sessions[-1].calls == []

    send = client.post(
        f"/api/onboarding/{session_id}/send-sms",
        json={
            "distance": 0.25,
            "track": VALID_TRACK,
            "start_time": 1700000000000,
            "end_time": 1700000000100,
        },
        headers=write_headers(csrf),
    )
    assert send.status_code == 200
    duplicate_send = client.post(
        f"/api/onboarding/{session_id}/send-sms",
        json={
            "distance": 0.25,
            "track": VALID_TRACK,
            "start_time": 1700000000000,
            "end_time": 1700000000100,
        },
        headers=write_headers(csrf),
    )
    assert duplicate_send.status_code == 409

    wrong_code = client.post(
        f"/api/onboarding/{session_id}/verify-sms",
        json={"code": "000000"},
        headers=write_headers(csrf),
    )
    assert wrong_code.status_code == 400
    good_code = client.post(
        f"/api/onboarding/{session_id}/verify-sms",
        json={"code": "123456"},
        headers=write_headers(csrf),
    )
    assert good_code.status_code == 200

    missing_password = client.post(
        f"/api/onboarding/{session_id}/complete",
        json={"service_password": ""},
        headers=write_headers(csrf),
    )
    assert missing_password.status_code == 422 or missing_password.status_code == 400

    complete = client.post(
        f"/api/onboarding/{session_id}/complete",
        json={"service_password": "123456", "note": "first"},
        headers=write_headers(csrf),
    )
    assert complete.status_code == 200
    duplicate = client.post(
        "/api/onboarding/challenge", json={"phone": PHONE}, headers=write_headers(csrf)
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "ACCOUNT_EXISTS"


def test_account_manual_query_soft_delete_restore_and_permanent_delete(client, runtime, db):
    csrf = setup_admin(client)
    _, result = _complete_onboarding(client, csrf)
    account_id = result["account"]["id"]

    manual = client.post(
        f"/api/accounts/{account_id}/query", headers=write_headers(csrf)
    )
    assert manual.status_code == 202
    deadline = time.time() + 5
    history_count = 0
    while time.time() < deadline:
        history = client.get(f"/api/history?account_id={account_id}&limit=50").json()
        history_count = history["total"]
        if history_count >= 2 and history["items"][0]["status"] == "success":
            break
        time.sleep(0.05)
    assert history_count >= 2
    assert history["items"][0]["status"] == "success"

    disabled = client.post(
        f"/api/accounts/{account_id}/disable", headers=write_headers(csrf)
    )
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"
    assert disabled.json()["enabled"] is False
    enabled = client.post(
        f"/api/accounts/{account_id}/enable", headers=write_headers(csrf)
    )
    assert enabled.status_code == 200
    assert enabled.json()["status"] == "normal"

    renamed = client.patch(
        f"/api/accounts/{account_id}",
        json={"note": "新备注"},
        headers=write_headers(csrf),
    )
    assert renamed.status_code == 200
    assert renamed.json()["note"] == "新备注"

    deleted = client.post(
        f"/api/accounts/{account_id}/delete", headers=write_headers(csrf)
    )
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "deleted"
    assert client.get("/api/accounts").json()["items"] == []
    all_accounts = client.get("/api/accounts?include_deleted=true").json()["items"]
    assert len(all_accounts) == 1
    assert all_accounts[0]["status"] == "deleted"

    restored = client.post(
        f"/api/accounts/{account_id}/restore", headers=write_headers(csrf)
    )
    assert restored.status_code == 200
    assert restored.json()["status"] in ("normal", "query_error", "pending_auth", "auth_invalid")

    wrong_confirm = client.post(
        f"/api/accounts/{account_id}/permanent-delete",
        json={"confirm_phone": "19900000000"},
        headers=write_headers(csrf),
    )
    assert wrong_confirm.status_code == 400
    deleted_final = client.post(
        f"/api/accounts/{account_id}/permanent-delete",
        json={"confirm_phone": PHONE},
        headers=write_headers(csrf),
    )
    assert deleted_final.status_code == 200
    assert client.get(f"/api/accounts/{account_id}").status_code == 404
    assert db.scalar("SELECT COUNT(*) FROM query_history WHERE account_id = ?", (account_id,)) == 0
    assert db.scalar("SELECT COUNT(*) FROM package_history WHERE account_id = ?", (account_id,)) == 0


def test_reauth_existing_account_updates_credentials(client, runtime, db):
    csrf = setup_admin(client)
    _, result = _complete_onboarding(client, csrf)
    account_id = result["account"]["id"]
    challenge = client.post(
        "/api/onboarding/challenge",
        json={"phone": PHONE, "account_id": account_id},
        headers=write_headers(csrf),
    )
    assert challenge.status_code == 200
    session_id = challenge.json()["session_id"]
    assert client.post(
        f"/api/onboarding/{session_id}/send-sms",
        json={
            "distance": 0.25,
            "track": VALID_TRACK,
            "start_time": 1700000000000,
            "end_time": 1700000000100,
        },
        headers=write_headers(csrf),
    ).status_code == 200
    assert client.post(
        f"/api/onboarding/{session_id}/verify-sms",
        json={"code": "123456"},
        headers=write_headers(csrf),
    ).status_code == 200
    completed = client.post(
        f"/api/onboarding/{session_id}/complete",
        json={"service_password": "654321", "note": "已重授权"},
        headers=write_headers(csrf),
    )
    assert completed.status_code == 200, completed.text
    account = completed.json()["account"]
    assert account["id"] == account_id
    assert account["note"] == "已重授权"
    assert db.scalar("SELECT COUNT(*) FROM accounts") == 1
