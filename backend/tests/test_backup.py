from __future__ import annotations

from pathlib import Path

import pytest

from app.crypto import CredentialCipher
from app.errors import AppError
from app.services.accounts import AccountService
from app.services.backup import BackupService
from tests.helpers import DEVICE_ID, PHONE, TOKEN


def _seed_account(db, settings, note="before"):
    accounts = AccountService(db, CredentialCipher(settings.encryption_key), settings)
    account_id = accounts.save_new_account(
        phone=PHONE,
        note=note,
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
    db.execute(
        "INSERT INTO query_history(account_id, trigger_type, status, started_at) VALUES (?, 'manual', 'success', '2026-12-18T00:00:00Z')",
        (account_id,),
    )
    return accounts, account_id


def test_backup_create_list_and_restore(db, settings):
    accounts, account_id = _seed_account(db, settings)
    service = BackupService(db, settings)
    created = service.create_backup()
    assert created["name"].startswith("sim-monitor-")
    assert created["name"].endswith(".sqlite3")
    assert created["size_bytes"] > 0
    assert (settings.backups_dir / created["name"]).is_file()
    listed = service.list_backups()
    assert listed[0]["name"] == created["name"]

    accounts.update_note(account_id, "after")
    db.execute("DELETE FROM query_history")
    assert accounts.get_account(account_id)["note"] == "after"

    restored = service.restore_backup(created["name"])
    assert restored["restored"] is True
    assert restored["requires_login"] is True
    assert restored["safety_backup"]
    assert accounts.get_account(account_id)["note"] == "before"
    assert db.scalar("SELECT COUNT(*) FROM query_history WHERE account_id = ?", (account_id,)) == 1
    assert len(service.list_backups()) >= 2


def test_invalid_backup_name_and_corrupt_file_rejected(db, settings):
    service = BackupService(db, settings)
    with pytest.raises(AppError) as bad_name:
        service.resolve_backup("../sim-monitor.sqlite3")
    assert bad_name.value.code == "INVALID_BACKUP_NAME"

    corrupt = settings.backups_dir / "sim-monitor-20260101-000000.sqlite3"
    corrupt.write_text("not a sqlite database", encoding="utf-8")
    with pytest.raises(AppError) as invalid:
        service.restore_backup(corrupt.name)
    assert invalid.value.code == "INVALID_BACKUP"
