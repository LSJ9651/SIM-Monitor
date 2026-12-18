from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..deps import AuthContext, get_container, require_admin, require_admin_write
from ..schemas import SchedulerUpdateRequest

router = APIRouter(prefix="/api/scheduler", tags=["scheduler"])


@router.get("")
def get_scheduler(
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    return get_container(request).scheduler_service.get_state()


@router.put("")
def update_scheduler(
    payload: SchedulerUpdateRequest,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.scheduler_service.update_schedule(payload.model_dump())


@router.post("/run-now", status_code=202)
def run_scheduler_now(
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    return get_container(request).scheduler_service.run_all_now()


@router.get("/runs")
def list_scheduler_runs(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    _context: AuthContext = Depends(require_admin),
):
    return {"items": get_container(request).scheduler_service.list_runs(limit)}
