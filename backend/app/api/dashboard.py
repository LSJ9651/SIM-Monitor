from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..deps import AuthContext, get_container, require_admin

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(
    request: Request,
    _context: AuthContext = Depends(require_admin),
):
    return get_container(request).dashboard.get_dashboard()
