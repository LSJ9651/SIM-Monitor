from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..deps import AuthContext, get_container, require_admin
from ..errors import AppError
from ..timeutil import parse_filter_datetime

router = APIRouter(prefix="/api/history", tags=["history"])


def _normalize_range(start: str | None, end: str | None) -> tuple[str | None, str | None]:
    start_iso = parse_filter_datetime(start, end_of_day=False)
    end_iso = parse_filter_datetime(end, end_of_day=True)
    if start and start_iso is None:
        raise AppError(400, "INVALID_START_TIME", "开始时间格式无效")
    if end and end_iso is None:
        raise AppError(400, "INVALID_END_TIME", "结束时间格式无效")
    return start_iso, end_iso


@router.get("")
def list_history(
    request: Request,
    account_id: int | None = None,
    start: str | None = None,
    end: str | None = None,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    start_iso, end_iso = _normalize_range(start, end)
    return container.accounts.list_history(
        account_id=account_id,
        start=start_iso,
        end=end_iso,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.get("/trends")
def history_trends(
    request: Request,
    account_id: int,
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(500, ge=1, le=1000),
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    container.accounts.get_account(account_id)
    start_iso, end_iso = _normalize_range(start, end)
    return {
        "items": container.accounts.list_trends(
            account_id=account_id, start=start_iso, end=end_iso, limit=limit
        )
    }


@router.get("/{history_id}")
def history_detail(
    history_id: int,
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    return container.accounts.get_history_detail(history_id)
