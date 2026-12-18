from __future__ import annotations

from ..database import Database
from ..timeutil import to_cn_datetime_text
from .accounts import AccountService
from .scheduler import SchedulerService


class DashboardService:
    def __init__(self, db: Database, accounts: AccountService, scheduler: SchedulerService):
        self.db = db
        self.accounts = accounts
        self.scheduler = scheduler

    def get_dashboard(self) -> dict:
        accounts = self.accounts.list_accounts(include_deleted=False)
        enabled = [account for account in accounts if account["enabled"]]
        abnormal = [
            account
            for account in accounts
            if account["status"] in ("pending_auth", "auth_invalid", "query_error")
        ]
        balance_values = [
            account["latest_balance_cents"]
            for account in accounts
            if account.get("latest_balance_cents") is not None
        ]
        total_balance_cents = sum(balance_values) if balance_values else 0
        failure_rows = self.db.fetchall(
            """
            SELECT q.id, q.account_id, q.started_at, q.finished_at, q.error_code,
                   q.error_message, a.phone, a.note
            FROM query_history q
            JOIN accounts a ON a.id = q.account_id
            WHERE q.status = 'failed'
            ORDER BY q.started_at DESC, q.id DESC
            LIMIT 10
            """
        )
        recent_failures = []
        for row in failure_rows:
            item = dict(row)
            item["started_at_beijing"] = to_cn_datetime_text(item.get("started_at"))
            item["finished_at_beijing"] = to_cn_datetime_text(item.get("finished_at"))
            recent_failures.append(item)
        scheduler_state = self.scheduler.get_state()
        return {
            "stats": {
                "total_accounts": len(accounts),
                "enabled_accounts": len(enabled),
                "abnormal_accounts": len(abnormal),
                "total_balance_cents": total_balance_cents,
                "total_balance_yuan": round(total_balance_cents / 100, 2),
            },
            "accounts": [self.accounts.serialize_account(account) for account in accounts],
            "recent_failures": recent_failures,
            "schedule": {
                "enabled": scheduler_state["schedule"]["enabled"],
                "next_run_at": scheduler_state["next_run_at"],
                "next_run_at_beijing": scheduler_state["next_run_at_beijing"],
                "last_run_at": scheduler_state["last_run_at"],
                "last_run_at_beijing": scheduler_state["last_run_at_beijing"],
                "last_status": scheduler_state["last_status"],
                "last_error": scheduler_state["last_error"],
                "busy": scheduler_state["busy"],
            },
        }
