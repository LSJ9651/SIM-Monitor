from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse

from ..deps import AuthContext, get_container, require_admin, require_admin_write
from ..errors import AppError
from ..schemas import RestoreRequest, RetentionUpdateRequest
from ..security import SESSION_COOKIE_NAME

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/status")
def system_status(
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    scheduler_state = container.scheduler_service.get_state()
    compact_scheduler = {
        "schedule": scheduler_state["schedule"],
        "next_run_at": scheduler_state["next_run_at"],
        "next_run_at_beijing": scheduler_state["next_run_at_beijing"],
        "last_run_at_beijing": scheduler_state["last_run_at_beijing"],
        "last_status": scheduler_state["last_status"],
        "busy": scheduler_state["busy"],
    }
    return container.settings_service.get_status(scheduler_state=compact_scheduler)


@router.get("/settings")
def get_system_settings(
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    return {"retention_days": container.settings_service.get_retention_days()}


@router.put("/settings")
def update_system_settings(
    payload: RetentionUpdateRequest,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return {"retention_days": container.settings_service.update_retention_days(payload.retention_days)}


@router.get("/logs")
def system_logs(
    request: Request,
    lines: int = Query(200, ge=1, le=500),
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    return {"lines": container.settings_service.read_logs(lines)}


@router.post("/retention/cleanup")
def cleanup_retention(
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    deleted = container.scheduler_service.cleanup_retention()
    return {"deleted_query_records": deleted}


@router.get("/backups")
def list_backups(
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    return {"items": container.backup_service.list_backups()}


@router.post("/backups")
def create_backup(
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.backup_service.create_backup()


@router.get("/backups/{name}")
def download_backup(
    name: str,
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    container = get_container(request)
    path = container.backup_service.resolve_backup(name)
    return FileResponse(
        path,
        media_type="application/vnd.sqlite3",
        filename=name,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/backups/{name}/restore")
def restore_backup(
    name: str,
    payload: RestoreRequest,
    request: Request,
    response: Response,
    _context: AuthContext = Depends(require_admin_write),
):
    if not payload.confirm:
        raise AppError(400, "CONFIRM_REQUIRED", "恢复备份需要明确确认")
    container = get_container(request)
    result = container.backup_service.restore_backup(name)
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        secure=container.settings.secure_cookies,
        httponly=True,
        samesite="strict",
    )
    return result
