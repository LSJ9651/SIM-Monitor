from __future__ import annotations

import json
from datetime import timedelta, timezone

import pytest
from apscheduler.schedulers.background import BackgroundScheduler

from app.crypto import CredentialCipher
from app.errors import AppError
from app.services.accounts import AccountService
from app.services.notifications import NotificationService
from app.services.scheduler import SchedulerService
from app.timeutil import APP_TZ, to_iso, utc_now, utc_now_iso
from tests.helpers import DEVICE_ID, PHONE, TOKEN


class StubQueryManager:
    def __init__(self):
        self.submitted = []
        self.busy = False

    def is_busy(self):
        return self.busy

    def submit_all(
        self,
        account_ids,
        *,
        query_trigger,
        run_callback=None,
        allow_when_busy=False,
    ):
        self.submitted.append(
            {
                "account_ids": list(account_ids),
                "query_trigger": query_trigger,
                "allow_when_busy": allow_when_busy,
            }
        )
        return True

    def wait_idle(self, timeout=None):
        return True

    def shutdown(self, wait=False):
        return None


def _services(db, settings):
    cipher = CredentialCipher(settings.encryption_key)
    accounts = AccountService(db, cipher, settings)
    notifications = NotificationService(db, settings)
    stub = StubQueryManager()
    scheduler = SchedulerService(
        db,
        accounts,
        stub,
        notifications,
        settings,
        scheduler=BackgroundScheduler(timezone=APP_TZ),
    )
    return accounts, notifications, stub, scheduler


def _seed_account(accounts, phone=PHONE):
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


def test_schedule_validation_and_daily_next_run(db, settings):
    accounts, _, _, scheduler = _services(db, settings)
    invalid_mode = {"enabled": True, "mode": "cron", "interval_minutes": 60, "daily_times": []}
    with pytest.raises(AppError):
        scheduler.update_schedule(invalid_mode)
    invalid_interval = {
        "enabled": True,
        "mode": "interval",
        "interval_minutes": 0,
        "daily_times": ["08:00"],
    }
    with pytest.raises(AppError):
        scheduler.update_schedule(invalid_interval)

    state = scheduler.update_schedule(
        {
            "enabled": True,
            "mode": "daily",
            "interval_minutes": 120,
            "daily_times": ["20:00", "08:00", "08:00"],
        }
    )
    assert state["schedule"]["daily_times"] == ["08:00", "20:00"]
    assert state["next_run_at"] is not None
    assert state["timezone"] == "Asia/Shanghai"

    # 00:30 UTC is 08:30 Beijing; the next daily slot is 20:00 Beijing (12:00 UTC).
    now = utc_now().replace(hour=0, minute=30, second=0, microsecond=0)
    next_run = scheduler._compute_next_run(
        {"enabled": True, "mode": "daily", "interval_minutes": 120, "daily_times": ["08:00", "20:00"]},
        {},
        now,
    )
    assert next_run.astimezone(APP_TZ).strftime("%H:%M") == "20:00"
    assert next_run.date() == now.astimezone(APP_TZ).date()

    # Interval mode: anchor 00:00 UTC, 120-minute interval, now 00:30 UTC -> 02:00 UTC.
    anchor = now.replace(hour=0, minute=0)
    next_interval = scheduler._compute_next_run(
        {"enabled": True, "mode": "interval", "interval_minutes": 120, "daily_times": ["08:00"]},
        {"active_since": to_iso(anchor)},
        now,
    )
    assert next_interval == anchor + timedelta(hours=2)


def test_catch_up_runs_only_latest_slot_once(db, settings):
    accounts, _, stub, scheduler = _services(db, settings)
    account_id = _seed_account(accounts)
    now = utc_now()
    anchor = now - timedelta(hours=3, minutes=5)
    scheduler._save_schedule_config(
        {"enabled": True, "mode": "interval", "interval_minutes": 60, "daily_times": ["08:00"]}
    )
    scheduler._save_schedule_state(
        {"active_since": to_iso(anchor), "last_claimed_slot_at": None}
    )

    scheduler.check_catch_up()
    assert len(stub.submitted) == 1
    assert stub.submitted[0]["account_ids"] == [account_id]
    assert stub.submitted[0]["query_trigger"] == "catchup"
    assert db.scalar("SELECT COUNT(*) FROM scheduler_runs") == 1

    scheduler.check_catch_up()
    assert len(stub.submitted) == 1
    assert db.scalar("SELECT COUNT(*) FROM scheduler_runs") == 1

    # The same slot key cannot be claimed twice.
    run = db.fetchone("SELECT slot_key, scheduled_for FROM scheduler_runs")
    assert scheduler._trigger_slot(
        run["slot_key"], utc_now(), trigger_type="catchup"
    ) is False
    assert db.scalar("SELECT COUNT(*) FROM scheduler_runs") == 1


def test_daily_catch_up_uses_latest_due_slot(db, settings):
    accounts, _, stub, scheduler = _services(db, settings)
    _seed_account(accounts)
    now = utc_now()
    anchor = now - timedelta(days=3)
    scheduler._save_schedule_config(
        {"enabled": True, "mode": "daily", "interval_minutes": 120, "daily_times": ["00:00", "12:00"]}
    )
    scheduler._save_schedule_state(
        {"active_since": to_iso(anchor), "last_claimed_slot_at": None}
    )
    scheduler.check_catch_up()
    assert len(stub.submitted) == 1
    scheduler.check_catch_up()
    assert len(stub.submitted) == 1


def test_run_all_now_and_finalize_run(db, settings):
    accounts, _, stub, scheduler = _services(db, settings)
    with pytest.raises(AppError) as no_accounts:
        scheduler.run_all_now()
    assert no_accounts.value.code == "NO_ENABLED_ACCOUNTS"
    account_id = _seed_account(accounts)
    accepted = scheduler.run_all_now()
    assert accepted["accepted"] is True
    assert len(stub.submitted) == 1
    assert stub.submitted[0]["account_ids"] == [account_id]
    run = db.fetchone("SELECT * FROM scheduler_runs WHERE id = ?", (accepted["run_id"],))
    assert run["status"] == "running"

    scheduler._finalize_run(
        accepted["run_id"],
        [
            {"status": "success", "account_id": account_id},
            {"status": "failed", "account_id": account_id, "error_message": "network"},
        ],
        trigger_type="manual_all",
    )
    run = db.fetchone("SELECT * FROM scheduler_runs WHERE id = ?", (accepted["run_id"],))
    assert run["status"] == "partial"
    assert run["success_accounts"] == 1
    assert run["failed_accounts"] == 1
    state = scheduler.get_schedule_state()
    assert state["last_status"] == "partial"


def test_retention_cleanup_keeps_accounts_and_recent_history(db, settings):
    accounts, _, _, scheduler = _services(db, settings)
    account_id = _seed_account(accounts)
    old_started = "2020-01-01T00:00:00Z"
    recent_started = to_iso(utc_now() - timedelta(days=1))
    with db.transaction() as conn:
        old_history = conn.execute(
            "INSERT INTO query_history(account_id, trigger_type, status, started_at) VALUES (?, 'manual', 'success', ?)",
            (account_id, old_started),
        ).lastrowid
        conn.execute(
            "INSERT INTO package_history(account_id, query_history_id, captured_at, package_index, title) VALUES (?, ?, ?, 0, 'old')",
            (account_id, old_history, old_started),
        )
        conn.execute(
            "INSERT INTO query_history(account_id, trigger_type, status, started_at) VALUES (?, 'manual', 'success', ?)",
            (account_id, recent_started),
        )
    scheduler.db.execute(
        "INSERT INTO system_settings(key, value, updated_at) VALUES ('retention_days', '30', ?) ON CONFLICT(key) DO UPDATE SET value='30'",
        (recent_started,),
    )
    deleted = scheduler.cleanup_retention()
    assert deleted == 1
    assert db.scalar("SELECT COUNT(*) FROM query_history WHERE id = ?", (old_history,)) == 0
    assert db.scalar("SELECT COUNT(*) FROM package_history WHERE account_id = ?", (account_id,)) == 0
    assert db.scalar("SELECT COUNT(*) FROM accounts WHERE id = ?", (account_id,)) == 1
    assert db.scalar("SELECT COUNT(*) FROM credentials WHERE account_id = ?", (account_id,)) == 1

def test_manual_all_finalize_sends_manual_summary_when_enabled(db, settings):
    accounts, notifications, _, scheduler = _services(db, settings)
    account_id = _seed_account(accounts)
    delivered = []
    notifications._deliver_once = lambda channel, target, subject, body: delivered.append(subject)
    notifications.update_settings(
        {
            "enabled": True,
            "channel": "email",
            "email_to": "owner@example.com",
            "telegram_chat_id": "",
            "notify_on_schedule": False,
            "notify_on_anomaly": False,
            "notify_on_manual": True,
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
    )
    accepted = scheduler.run_all_now()
    scheduler._finalize_run(
        accepted["run_id"],
        [
            {
                "status": "success",
                "account_id": account_id,
                "summary": {
                    "balance_cents": 2490,
                    "balance_yuan": 24.9,
                    "flow_used_kb": 0,
                    "flow_total_kb": 409600,
                    "flow_remaining_kb": 409600,
                    "common_used_kb": 0,
                    "common_balance_kb": 409600,
                    "common_total_kb": 409600,
                    "common_over_kb": 0,
                    "special_used_kb": 0,
                    "special_balance_kb": 0,
                    "special_total_kb": 0,
                    "special_over_kb": 0,
                    "special_provided": True,
                    "voice_balance_minutes": 0,
                    "voice_total_minutes": 0,
                },
                "packages": [],
                "finished_at": utc_now_iso(),
            }
        ],
        trigger_type="manual_all",
    )
    assert delivered == ["[SIM-Monitor] 手动查询完成"]
    log = notifications.list_logs()[0]
    assert log["event_type"] == "manual_summary"
    assert log["status"] == "sent"
