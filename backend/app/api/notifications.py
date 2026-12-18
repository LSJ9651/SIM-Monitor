from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..deps import AuthContext, get_container, require_admin, require_admin_write
from ..schemas import NotificationSettingsUpdate

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("/settings")
def get_notification_settings(
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    return get_container(request).notifications.get_settings()


@router.put("/settings")
def update_notification_settings(
    payload: NotificationSettingsUpdate,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.notifications.update_settings(payload.model_dump())


@router.post("/test")
def test_notification(
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    return get_container(request).notifications.send_test()


@router.get("/logs")
def notification_logs(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    _context: AuthContext = Depends(require_admin),
):
    return {"items": get_container(request).notifications.list_logs(limit)}


@router.get("/events")
def notification_events(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    _context: AuthContext = Depends(require_admin),
):
    return {"items": get_container(request).notifications.list_events(limit)}
