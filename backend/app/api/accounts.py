from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..deps import AuthContext, get_container, require_admin, require_admin_write
from ..errors import AppError
from ..schemas import NoteUpdateRequest, PermanentDeleteRequest

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


@router.get("")
def list_accounts(
    request: Request,
    include_deleted: bool = Query(False),
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    return {"items": container.accounts.list_accounts(include_deleted=include_deleted)}


@router.get("/{account_id}")
def get_account(
    account_id: int,
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    return container.accounts.get_account(account_id)


@router.patch("/{account_id}")
def update_account(
    account_id: int,
    payload: NoteUpdateRequest,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.accounts.update_note(account_id, payload.note)


@router.post("/{account_id}/query", status_code=202)
def query_account(
    account_id: int,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    account = container.accounts.get_account_raw(account_id)
    if account.get("deleted_at"):
        raise AppError(409, "ACCOUNT_DELETED", "已删除账户不能查询")
    accepted, message = container.query_manager.submit_account(account_id, trigger_type="manual")
    if not accepted:
        raise AppError(409, "QUERY_BUSY", message)
    return {"accepted": True, "message": message}


@router.post("/{account_id}/enable")
def enable_account(
    account_id: int,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.accounts.set_enabled(account_id, True)


@router.post("/{account_id}/disable")
def disable_account(
    account_id: int,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.accounts.set_enabled(account_id, False)


@router.post("/{account_id}/delete")
def soft_delete_account(
    account_id: int,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.accounts.soft_delete(account_id)


@router.post("/{account_id}/restore")
def restore_account(
    account_id: int,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.accounts.restore(account_id)


@router.post("/{account_id}/permanent-delete")
def permanent_delete_account(
    account_id: int,
    payload: PermanentDeleteRequest,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    container.accounts.permanent_delete(account_id, payload.confirm_phone)
    return {"deleted": True}
