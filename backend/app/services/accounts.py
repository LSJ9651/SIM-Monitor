from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..config import Settings
from ..crypto import CredentialCipher
from ..database import Database
from ..errors import AppError
from ..timeutil import utc_now_iso


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def _kb_to_gb(value: int | None) -> float | None:
    if value is None:
        return None
    return round(value / (1024 * 1024), 4)


def _kb_to_mb(value: int | None) -> float | None:
    if value is None:
        return None
    return round(value / 1024, 2)


class AccountService:
    def __init__(self, db: Database, cipher: CredentialCipher, settings: Settings):
        self.db = db
        self.cipher = cipher
        self.settings = settings

    def _derive_status(self, row: dict) -> str:
        if row.get("deleted_at"):
            return "deleted"
        if not row.get("enabled"):
            return "disabled"
        auth_status = row.get("auth_status")
        if auth_status in ("pending_auth", "auth_invalid"):
            return auth_status
        if row.get("query_status") == "failed":
            return "query_error"
        return "normal"

    def serialize_account(self, row: sqlite3.Row | dict, *, detail: bool = False) -> dict:
        data = dict(row)
        data["enabled"] = bool(data.get("enabled"))
        data["status"] = self._derive_status(data)
        data["latest_balance_yuan"] = (
            round(data["latest_balance_cents"] / 100, 2)
            if data.get("latest_balance_cents") is not None
            else None
        )
        data["latest_flow_used_mb"] = _kb_to_mb(data.get("latest_flow_used_kb"))
        data["latest_flow_total_mb"] = _kb_to_mb(data.get("latest_flow_total_kb"))
        data["latest_flow_remaining_mb"] = _kb_to_mb(data.get("latest_flow_remaining_kb"))
        data["latest_flow_total_gb"] = _kb_to_gb(data.get("latest_flow_total_kb"))
        data["latest_flow_used_gb"] = _kb_to_gb(data.get("latest_flow_used_kb"))
        data["latest_flow_remaining_gb"] = _kb_to_gb(data.get("latest_flow_remaining_kb"))
        summary_raw = data.pop("latest_summary_json", None)
        if detail and summary_raw:
            try:
                data["latest_summary"] = json.loads(summary_raw)
            except (TypeError, ValueError):
                data["latest_summary"] = None
        return data

    def list_accounts(self, *, include_deleted: bool = False) -> list[dict]:
        where = "" if include_deleted else "WHERE deleted_at IS NULL"
        rows = self.db.fetchall(
            f"SELECT * FROM accounts {where} ORDER BY deleted_at IS NOT NULL, id DESC"
        )
        return [self.serialize_account(row) for row in rows]

    def get_account(self, account_id: int, *, include_deleted: bool = True) -> dict:
        row = self.db.fetchone("SELECT * FROM accounts WHERE id = ?", (account_id,))
        if row is None or (row["deleted_at"] and not include_deleted):
            raise AppError(404, "ACCOUNT_NOT_FOUND", "账户不存在")
        return self.serialize_account(row, detail=True)

    def get_account_raw(self, account_id: int) -> dict:
        row = self.db.fetchone("SELECT * FROM accounts WHERE id = ?", (account_id,))
        if row is None:
            raise AppError(404, "ACCOUNT_NOT_FOUND", "账户不存在")
        return dict(row)

    def get_account_by_phone(self, phone: str) -> dict | None:
        row = self.db.fetchone("SELECT * FROM accounts WHERE phone = ?", (phone,))
        return _row_to_dict(row)

    def update_note(self, account_id: int, note: str) -> dict:
        clean = (note or "").strip()
        if len(clean) > 100:
            raise AppError(400, "NOTE_TOO_LONG", "备注不能超过 100 个字符")
        rowcount = self.db.execute_rowcount(
            "UPDATE accounts SET note = ?, updated_at = ? WHERE id = ?",
            (clean, utc_now_iso(), account_id),
        )
        if rowcount == 0:
            raise AppError(404, "ACCOUNT_NOT_FOUND", "账户不存在")
        return self.get_account(account_id)

    def set_enabled(self, account_id: int, enabled: bool) -> dict:
        row = self.get_account_raw(account_id)
        if row.get("deleted_at"):
            raise AppError(409, "ACCOUNT_DELETED", "已删除账户需先恢复后才能启用")
        self.db.execute(
            "UPDATE accounts SET enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, utc_now_iso(), account_id),
        )
        return self.get_account(account_id)

    def soft_delete(self, account_id: int) -> dict:
        row = self.get_account_raw(account_id)
        if row.get("deleted_at"):
            raise AppError(409, "ACCOUNT_ALREADY_DELETED", "账户已经删除")
        now = utc_now_iso()
        self.db.execute(
            "UPDATE accounts SET deleted_at = ?, enabled = 0, updated_at = ? WHERE id = ?",
            (now, now, account_id),
        )
        return self.get_account(account_id)

    def restore(self, account_id: int) -> dict:
        row = self.get_account_raw(account_id)
        if not row.get("deleted_at"):
            raise AppError(409, "ACCOUNT_NOT_DELETED", "账户当前未删除")
        credential = self.db.fetchone(
            "SELECT account_id FROM credentials WHERE account_id = ?", (account_id,)
        )
        auth_status = row.get("auth_status") or "normal"
        if credential is None:
            auth_status = "pending_auth"
        self.db.execute(
            "UPDATE accounts SET deleted_at = NULL, enabled = 1, auth_status = ?, updated_at = ? WHERE id = ?",
            (auth_status, utc_now_iso(), account_id),
        )
        return self.get_account(account_id)

    def permanent_delete(self, account_id: int, confirm_phone: str) -> None:
        row = self.get_account_raw(account_id)
        if (confirm_phone or "").strip() != row["phone"]:
            raise AppError(400, "PHONE_CONFIRM_MISMATCH", "确认手机号与账户手机号不一致")
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))

    def load_credentials(self, account_id: int) -> dict:
        row = self.db.fetchone("SELECT * FROM credentials WHERE account_id = ?", (account_id,))
        if row is None:
            raise AppError(409, "CREDENTIALS_MISSING", "账户凭证不存在，请重新授权")
        password = self.cipher.decrypt(row["password_enc"])
        device_id = self.cipher.decrypt(row["device_id_enc"])
        token = self.cipher.decrypt(row["token_enc"]) if row["token_enc"] else ""
        login_info: dict[str, Any] = {}
        if row["login_info_enc"]:
            try:
                parsed = json.loads(self.cipher.decrypt(row["login_info_enc"]))
                if isinstance(parsed, dict):
                    login_info = parsed
            except (ValueError, TypeError):
                login_info = {}
        if token:
            login_info["token"] = token
        login_info["phonenum"] = self.get_account_raw(account_id)["phone"]
        login_info["password"] = password
        return {
            "password": password,
            "device_id": device_id,
            "token": token,
            "login_info": login_info,
            "token_updated_at": row["token_updated_at"],
            "device_id_bound_at": row["device_id_bound_at"],
        }

    def save_new_account(
        self,
        *,
        phone: str,
        note: str,
        password: str,
        device_id: str,
        login_info: dict,
        account_id: int | None = None,
    ) -> int:
        now = utc_now_iso()
        token = str(login_info.get("token") or "")
        login_info_json = json.dumps(login_info, ensure_ascii=False, separators=(",", ":"))
        with self.db.transaction() as conn:
            if account_id is None:
                existing = conn.execute(
                    "SELECT id, deleted_at FROM accounts WHERE phone = ?", (phone,)
                ).fetchone()
                if existing is not None:
                    if existing["deleted_at"]:
                        raise AppError(
                            409,
                            "ACCOUNT_PHONE_DELETED",
                            "该手机号存在已删除账户，请先在账户列表中恢复，或永久删除后重新添加",
                        )
                    raise AppError(409, "ACCOUNT_EXISTS", "该手机号已经存在")
                cursor = conn.execute(
                    """
                    INSERT INTO accounts(
                        phone, note, carrier, enabled, auth_status, query_status,
                        created_at, updated_at
                    ) VALUES (?, ?, 'telecom', 1, 'normal', 'never', ?, ?)
                    """,
                    (phone, (note or "").strip()[:100], now, now),
                )
                account_id = int(cursor.lastrowid)
            else:
                existing = conn.execute(
                    "SELECT id, phone, deleted_at FROM accounts WHERE id = ?", (account_id,)
                ).fetchone()
                if existing is None:
                    raise AppError(404, "ACCOUNT_NOT_FOUND", "账户不存在")
                if existing["deleted_at"]:
                    raise AppError(409, "ACCOUNT_DELETED", "已删除账户不能直接重新授权")
                if existing["phone"] != phone:
                    raise AppError(400, "PHONE_MISMATCH", "重新授权手机号与账户不一致")
                conn.execute(
                    """
                    UPDATE accounts
                    SET note = CASE WHEN ? != '' THEN ? ELSE note END,
                        enabled = 1, auth_status = 'normal', last_error = NULL,
                        consecutive_failures = 0, updated_at = ?
                    WHERE id = ?
                    """,
                    ((note or "").strip()[:100], (note or "").strip()[:100], now, account_id),
                )
            conn.execute(
                """
                INSERT INTO credentials(
                    account_id, password_enc, device_id_enc, token_enc, login_info_enc,
                    device_id_bound_at, token_updated_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                    password_enc = excluded.password_enc,
                    device_id_enc = excluded.device_id_enc,
                    token_enc = excluded.token_enc,
                    login_info_enc = excluded.login_info_enc,
                    device_id_bound_at = excluded.device_id_bound_at,
                    token_updated_at = excluded.token_updated_at,
                    updated_at = excluded.updated_at
                """,
                (
                    account_id,
                    self.cipher.encrypt(password),
                    self.cipher.encrypt(device_id),
                    self.cipher.encrypt(token) if token else "",
                    self.cipher.encrypt(login_info_json),
                    now,
                    now,
                    now,
                ),
            )
        return int(account_id)

    def update_login_info(self, account_id: int, login_info: dict) -> None:
        token = str(login_info.get("token") or "")
        now = utc_now_iso()
        self.db.execute(
            """
            UPDATE credentials
            SET token_enc = ?, login_info_enc = ?, token_updated_at = ?, updated_at = ?
            WHERE account_id = ?
            """,
            (
                self.cipher.encrypt(token) if token else "",
                self.cipher.encrypt(json.dumps(login_info, ensure_ascii=False, separators=(",", ":"))),
                now,
                now,
                account_id,
            ),
        )

    def list_history(
        self,
        *,
        account_id: int | None = None,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        where: list[str] = []
        params: list[Any] = []
        if account_id is not None:
            where.append("q.account_id = ?")
            params.append(account_id)
        if start:
            where.append("q.started_at >= ?")
            params.append(start)
        if end:
            where.append("q.started_at <= ?")
            params.append(end)
        if status:
            if status not in ("running", "success", "failed"):
                raise AppError(400, "INVALID_STATUS", "无效的查询状态")
            where.append("q.status = ?")
            params.append(status)
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        limit = max(1, min(int(limit), 1000))
        offset = max(0, int(offset))
        total = self.db.scalar(f"SELECT COUNT(*) FROM query_history q {where_sql}", params)
        rows = self.db.fetchall(
            f"""
            SELECT q.*, a.phone, a.note
            FROM query_history q
            JOIN accounts a ON a.id = q.account_id
            {where_sql}
            ORDER BY q.started_at DESC, q.id DESC
            LIMIT ? OFFSET ?
            """,
            params + [limit, offset],
        )
        return {"items": [dict(row) for row in rows], "total": int(total or 0), "limit": limit, "offset": offset}

    def list_trends(
        self,
        *,
        account_id: int,
        start: str | None = None,
        end: str | None = None,
        limit: int = 500,
    ) -> list[dict]:
        where = ["account_id = ?", "status = 'success'"]
        params: list[Any] = [account_id]
        if start:
            where.append("started_at >= ?")
            params.append(start)
        if end:
            where.append("started_at <= ?")
            params.append(end)
        limit = max(1, min(int(limit), 1000))
        rows = self.db.fetchall(
            f"""
            SELECT * FROM (
                SELECT id, started_at, finished_at, balance_cents, balance_yuan,
                       flow_used_kb, flow_total_kb, flow_remaining_kb,
                       common_used_kb, common_total_kb, special_used_kb, special_total_kb,
                       voice_used_minutes, voice_total_minutes, package_count
                FROM query_history
                WHERE {' AND '.join(where)}
                ORDER BY started_at DESC, id DESC
                LIMIT ?
            )
            ORDER BY started_at ASC, id ASC
            """,
            params + [limit],
        )
        return [dict(row) for row in rows]
    def get_history_detail(self, history_id: int) -> dict:
        row = self.db.fetchone(
            """
            SELECT q.*, a.phone, a.note
            FROM query_history q
            JOIN accounts a ON a.id = q.account_id
            WHERE q.id = ?
            """,
            (history_id,),
        )
        if row is None:
            raise AppError(404, "HISTORY_NOT_FOUND", "查询记录不存在")
        item = dict(row)
        summary_raw = item.pop("summary_json", None)
        summary = None
        if summary_raw:
            try:
                summary = json.loads(summary_raw)
            except ValueError:
                summary = None
        package_rows = self.db.fetchall(
            "SELECT * FROM package_history WHERE query_history_id = ? ORDER BY package_index",
            (history_id,),
        )
        packages = []
        for package in package_rows:
            pkg = dict(package)
            try:
                pkg["products"] = json.loads(pkg.pop("products_json"))
            except ValueError:
                pkg["products"] = []
            packages.append(pkg)
        item["summary"] = summary
        item["packages"] = packages
        return item
