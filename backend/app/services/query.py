from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..config import Settings
from ..database import Database
from ..errors import AppError, CryptoError, ParseError, TelecomError
from ..telecom.client import TelecomClient, extract_query_data
from ..telecom.parser import normalize_flux_packages, normalize_important_data
from ..timeutil import utc_now_iso
from .accounts import AccountService
from .notifications import NotificationService

logger = logging.getLogger(__name__)

AUTH_ERROR_CODES = {
    "DEVICE_NOT_TRUSTED",
    "LOGIN_FAILED",
    "LOGIN_TOKEN_MISSING",
    "TOKEN_INVALID",
    "CREDENTIALS_MISSING",
    "AUTH_INVALID",
}


class QueryService:
    def __init__(
        self,
        db: Database,
        accounts: AccountService,
        notifications: NotificationService,
        settings: Settings,
        *,
        client_factory: Callable[[], TelecomClient] | None = None,
    ):
        self.db = db
        self.accounts = accounts
        self.notifications = notifications
        self.settings = settings
        self._client_factory = client_factory or (
            lambda: TelecomClient(query_retries=settings.telecom_query_retries)
        )

    def recover_interrupted_queries(self) -> None:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE query_history
                SET status = 'failed', finished_at = ?, error_code = 'INTERRUPTED',
                    error_category = 'system', error_message = '上次查询因服务重启中断'
                WHERE status = 'running'
                """,
                (now,),
            )
            conn.execute(
                """
                UPDATE accounts
                SET query_status = 'failed', last_error = '上次查询因服务重启中断', updated_at = ?
                WHERE query_status = 'running'
                """,
                (now,),
            )

    def query_account(self, account_id: int, trigger_type: str = "manual") -> dict:
        account = self.accounts.get_account_raw(account_id)
        if account.get("deleted_at"):
            raise AppError(409, "ACCOUNT_DELETED", "已删除账户不能执行查询")
        history_id, started_at = self._start_history(account_id, trigger_type)
        state = {"relogin_attempted": False, "relogin_succeeded": False}
        try:
            credentials = self.accounts.load_credentials(account_id)
            client = self._client_factory()
            client.set_login_info(credentials["login_info"])
            current_token = credentials["token"]
            if not current_token:
                self._relogin(client, account, credentials, state)
                current_token = str(credentials["token"] or "")

            important_data = self._fetch_important(
                client=client,
                account=account,
                credentials=credentials,
                current_token=current_token,
                state=state,
            )
            summary = normalize_important_data(important_data, captured_at=utc_now_iso())
            current_token = str(credentials["token"] or "")

            flux_data = self._fetch_flux_packages(
                client=client,
                account=account,
                credentials=credentials,
                current_token=current_token,
                state=state,
            )
            packages = normalize_flux_packages(flux_data)
            summary["package_count"] = len(packages)
            finished_at = utc_now_iso()
            self._save_success(
                account_id=account_id,
                history_id=history_id,
                summary=summary,
                packages=packages,
                finished_at=finished_at,
                state=state,
            )
            try:
                self.notifications.handle_query_anomalies(
                    account=account,
                    summary=summary,
                    error_code=None,
                    consecutive_failures=0,
                    auth_error=False,
                )
            except Exception as exc:
                logger.warning("Notification evaluation failed for account %s: %s", account_id, type(exc).__name__)
            return {
                "status": "success",
                "account_id": account_id,
                "history_id": history_id,
                "started_at": started_at,
                "finished_at": finished_at,
                "summary": summary,
                "packages": packages,
                "relogin_attempted": state["relogin_attempted"],
                "relogin_succeeded": state["relogin_succeeded"],
            }
        except AppError as exc:
            return self._handle_failure(
                account=account,
                history_id=history_id,
                started_at=started_at,
                code=exc.code,
                message=exc.message,
                category="application",
                state=state,
            )
        except (TelecomError, ParseError) as exc:
            return self._handle_failure(
                account=account,
                history_id=history_id,
                started_at=started_at,
                code=exc.code,
                message=exc.message,
                category=exc.category,
                state=state,
            )
        except CryptoError:
            return self._handle_failure(
                account=account,
                history_id=history_id,
                started_at=started_at,
                code="CREDENTIALS_INVALID",
                message="已保存的凭证无法解密，请检查加密密钥或重新授权",
                category="auth",
                state=state,
            )
        except Exception as exc:
            logger.error("Unexpected query error for account %s: %s", account_id, type(exc).__name__)
            return self._handle_failure(
                account=account,
                history_id=history_id,
                started_at=started_at,
                code="INTERNAL_ERROR",
                message="查询过程中出现内部错误",
                category="system",
                state=state,
            )

    def _fetch_important(
        self,
        *,
        client: TelecomClient,
        account: dict,
        credentials: dict,
        current_token: str,
        state: dict,
    ) -> dict:
        response = client.qry_important_data(token=current_token)
        if client.is_token_invalid(response):
            self._relogin(client, account, credentials, state)
            current_token = str(credentials["token"] or "")
            response = client.qry_important_data(token=current_token)
            if client.is_token_invalid(response):
                raise TelecomError("TOKEN_INVALID", "Token 已失效且自动重新登录后仍无法查询", category="auth")
        return extract_query_data(response, "重要数据")

    def _fetch_flux_packages(
        self,
        *,
        client: TelecomClient,
        account: dict,
        credentials: dict,
        current_token: str,
        state: dict,
    ) -> dict:
        response = client.user_flux_package(token=current_token)
        if client.is_token_invalid(response):
            self._relogin(client, account, credentials, state)
            current_token = str(credentials["token"] or "")
            response = client.user_flux_package(token=current_token)
            if client.is_token_invalid(response):
                raise TelecomError("TOKEN_INVALID", "Token 已失效且自动重新登录后仍无法查询流量包", category="auth")
        return extract_query_data(response, "流量包")

    def _relogin(self, client: TelecomClient, account: dict, credentials: dict, state: dict) -> None:
        if state["relogin_attempted"]:
            raise TelecomError("TOKEN_INVALID", "Token 已失效且自动重新登录未成功", category="auth")
        state["relogin_attempted"] = True
        try:
            result = client.authenticate_device(
                account["phone"], credentials["password"], credentials["device_id"]
            )
        except TelecomError:
            raise
        except Exception as exc:
            raise TelecomError("LOGIN_FAILED", "自动重新登录失败", category="auth") from exc
        login_info = result["login_info"]
        client.set_login_info(login_info)
        self.accounts.update_login_info(int(account["id"]), login_info)
        credentials["token"] = login_info["token"]
        credentials["login_info"] = login_info
        state["relogin_succeeded"] = True

    def _start_history(self, account_id: int, trigger_type: str) -> tuple[int, str]:
        if trigger_type not in ("initial", "scheduled", "manual", "catchup"):
            trigger_type = "manual"
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO query_history(account_id, trigger_type, status, started_at)
                VALUES (?, ?, 'running', ?)
                """,
                (account_id, trigger_type, now),
            )
            history_id = int(cursor.lastrowid)
            conn.execute(
                """
                UPDATE accounts
                SET query_status = 'running', last_query_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (now, now, account_id),
            )
        return history_id, now

    def _save_success(
        self,
        *,
        account_id: int,
        history_id: int,
        summary: dict,
        packages: list[dict],
        finished_at: str,
        state: dict,
    ) -> None:
        summary_json = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
        package_count = len(packages)
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE query_history
                SET status = 'success', finished_at = ?,
                    balance_cents = ?, balance_yuan = ?,
                    flow_used_kb = ?, flow_total_kb = ?, flow_remaining_kb = ?,
                    common_used_kb = ?, common_total_kb = ?,
                    special_used_kb = ?, special_total_kb = ?,
                    voice_used_minutes = ?, voice_balance_minutes = ?, voice_total_minutes = ?,
                    package_count = ?, summary_json = ?,
                    relogin_attempted = ?, relogin_succeeded = ?
                WHERE id = ?
                """,
                (
                    finished_at,
                    summary["balance_cents"],
                    summary["balance_yuan"],
                    summary["flow_used_kb"],
                    summary["flow_total_kb"],
                    summary["flow_remaining_kb"],
                    summary["common_used_kb"],
                    summary["common_total_kb"],
                    summary["special_used_kb"],
                    summary["special_total_kb"],
                    summary.get("voice_used_minutes"),
                    summary.get("voice_balance_minutes"),
                    summary.get("voice_total_minutes"),
                    package_count,
                    summary_json,
                    int(bool(state["relogin_attempted"])),
                    int(bool(state["relogin_succeeded"])),
                    history_id,
                ),
            )
            for index, package in enumerate(packages):
                conn.execute(
                    """
                    INSERT INTO package_history(
                        account_id, query_history_id, captured_at, package_index,
                        title, product_count, products_json, total_kb, used_kb, balance_kb
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL)
                    """,
                    (
                        account_id,
                        history_id,
                        finished_at,
                        index,
                        package.get("title") or "",
                        int(package.get("product_count") or 0),
                        json.dumps(package.get("products") or [], ensure_ascii=False, separators=(",", ":")),
                    ),
                )
            conn.execute(
                """
                UPDATE accounts
                SET query_status = 'success', last_query_at = ?, last_success_at = ?,
                    last_error = NULL, consecutive_failures = 0, auth_status = 'normal',
                    latest_balance_cents = ?, latest_flow_used_kb = ?, latest_flow_total_kb = ?,
                    latest_flow_remaining_kb = ?, latest_common_used_kb = ?, latest_common_total_kb = ?,
                    latest_special_used_kb = ?, latest_special_total_kb = ?,
                    latest_voice_used = ?, latest_voice_total = ?, latest_package_count = ?,
                    latest_summary_json = ?, latest_query_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    finished_at,
                    finished_at,
                    summary["balance_cents"],
                    summary["flow_used_kb"],
                    summary["flow_total_kb"],
                    summary["flow_remaining_kb"],
                    summary["common_used_kb"],
                    summary["common_total_kb"],
                    summary["special_used_kb"],
                    summary["special_total_kb"],
                    summary.get("voice_used_minutes"),
                    summary.get("voice_total_minutes"),
                    package_count,
                    summary_json,
                    history_id,
                    finished_at,
                    account_id,
                ),
            )

    def _handle_failure(
        self,
        *,
        account: dict,
        history_id: int,
        started_at: str,
        code: str,
        message: str,
        category: str,
        state: dict,
    ) -> dict:
        finished_at = utc_now_iso()
        safe_message = (message or "查询失败")[:300]
        account_id = int(account["id"])
        mark_auth_invalid = code in AUTH_ERROR_CODES
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE query_history
                SET status = 'failed', finished_at = ?, error_code = ?, error_message = ?,
                    error_category = ?, relogin_attempted = ?, relogin_succeeded = ?
                WHERE id = ?
                """,
                (
                    finished_at,
                    code,
                    safe_message,
                    category,
                    int(bool(state["relogin_attempted"])),
                    int(bool(state["relogin_succeeded"])),
                    history_id,
                ),
            )
            if mark_auth_invalid:
                conn.execute(
                    """
                    UPDATE accounts
                    SET query_status = 'failed', auth_status = 'auth_invalid',
                        last_query_at = ?, last_error = ?, consecutive_failures = consecutive_failures + 1,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (finished_at, safe_message, finished_at, account_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE accounts
                    SET query_status = 'failed', last_query_at = ?, last_error = ?,
                        consecutive_failures = consecutive_failures + 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (finished_at, safe_message, finished_at, account_id),
                )
            consecutive_failures = conn.execute(
                "SELECT consecutive_failures FROM accounts WHERE id = ?", (account_id,)
            ).fetchone()["consecutive_failures"]
        try:
            self.notifications.handle_query_anomalies(
                account=account,
                summary=None,
                error_code=code,
                consecutive_failures=int(consecutive_failures or 0),
                error_message=safe_message,
                auth_error=mark_auth_invalid,
            )
        except Exception as exc:
            logger.warning("Notification evaluation failed for account %s: %s", account_id, type(exc).__name__)
        return {
            "status": "failed",
            "account_id": account_id,
            "history_id": history_id,
            "started_at": started_at,
            "finished_at": finished_at,
            "error_code": code,
            "error_message": safe_message,
            "category": category,
            "relogin_attempted": state["relogin_attempted"],
            "relogin_succeeded": state["relogin_succeeded"],
        }


class QueryJobManager:
    """Single-worker queue with per-account duplicate protection."""

    def __init__(self, query_service: QueryService):
        self.query_service = query_service
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sim-query")
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._pending_single: set[int] = set()
        self._running: set[int] = set()
        self._pending_all = 0

    def submit_account(self, account_id: int, trigger_type: str = "manual") -> tuple[bool, str]:
        with self._condition:
            if self._pending_all > 0:
                return False, "当前有批量查询任务，请稍后再试"
            if account_id in self._pending_single or account_id in self._running:
                return False, "该手机号正在查询中"
            self._pending_single.add(account_id)
        future = self._executor.submit(self._run_single, account_id, trigger_type)
        future.add_done_callback(lambda _: self._finish_single(account_id))
        return True, "已加入查询队列"

    def submit_all(
        self,
        account_ids: list[int],
        *,
        query_trigger: str,
        run_callback: Callable[[list[dict]], None] | None = None,
        allow_when_busy: bool = False,
    ) -> bool:
        with self._condition:
            if not allow_when_busy and (self._pending_all > 0 or self._pending_single or self._running):
                return False
            self._pending_all += 1
        future = self._executor.submit(
            self._run_all, list(account_ids), query_trigger, run_callback
        )
        future.add_done_callback(self._finish_all)
        return True

    def _run_single(self, account_id: int, trigger_type: str) -> None:
        with self._condition:
            self._pending_single.discard(account_id)
            self._running.add(account_id)
        try:
            outcome = self.query_service.query_account(account_id, trigger_type)
            if trigger_type == "manual":
                self._send_manual_summary(account_id, outcome)
        finally:
            with self._condition:
                self._running.discard(account_id)
                self._condition.notify_all()

    def _send_manual_summary(self, account_id: int, outcome: dict) -> None:
        try:
            account = self.query_service.accounts.get_account_raw(account_id)
            self.query_service.notifications.send_manual_summary(
                [{"account": account, "outcome": outcome}]
            )
        except Exception as exc:
            logger.warning(
                "Manual summary notification failed for account %s: %s",
                account_id,
                type(exc).__name__,
            )

    def _finish_single(self, account_id: int) -> None:
        with self._condition:
            self._pending_single.discard(account_id)
            self._condition.notify_all()

    def _run_all(
        self,
        account_ids: list[int],
        query_trigger: str,
        run_callback: Callable[[list[dict]], None] | None,
    ) -> None:
        results: list[dict] = []
        try:
            for account_id in account_ids:
                with self._condition:
                    self._running.add(account_id)
                try:
                    results.append(self.query_service.query_account(account_id, query_trigger))
                except Exception as exc:
                    logger.error("Query job failed for account %s: %s", account_id, type(exc).__name__)
                    results.append(
                        {
                            "status": "failed",
                            "account_id": account_id,
                            "error_code": "INTERNAL_ERROR",
                            "error_message": "查询任务执行失败",
                        }
                    )
                finally:
                    with self._condition:
                        self._running.discard(account_id)
            if run_callback is not None:
                try:
                    run_callback(results)
                except Exception as exc:
                    logger.error("Query run callback failed: %s", type(exc).__name__)
        finally:
            with self._condition:
                self._pending_all = max(0, self._pending_all - 1)
                self._condition.notify_all()

    def _finish_all(self, _future) -> None:
        with self._condition:
            self._condition.notify_all()

    def is_busy(self) -> bool:
        with self._condition:
            return self._pending_all > 0 or bool(self._pending_single) or bool(self._running)

    def wait_idle(self, timeout: float | None = None) -> bool:
        with self._condition:
            return self._condition.wait_for(
                lambda: self._pending_all == 0 and not self._pending_single and not self._running,
                timeout=timeout,
            )

    def shutdown(self, wait: bool = False) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=False)
