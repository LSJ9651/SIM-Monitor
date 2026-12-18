from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from ..deps import AuthContext, _set_session_cookie, get_container, require_admin, require_admin_write
from ..schemas import ChangePasswordRequest, LoginRequest, SetupRequest
from ..security import SESSION_COOKIE_NAME

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/status")
def auth_status(request: Request):
    container = get_container(request)
    return {"setup_required": container.auth_service.setup_required()}


@router.post("/setup")
def setup_admin(payload: SetupRequest, request: Request, response: Response):
    container = get_container(request)
    raw_token, session = container.auth_service.setup_admin(
        payload.password, user_agent=request.headers.get("user-agent", "")
    )
    _set_session_cookie(response, container, raw_token)
    return {"authenticated": True, "csrf_token": session.csrf_token}


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response):
    container = get_container(request)
    raw_token, session = container.auth_service.login(
        payload.password, user_agent=request.headers.get("user-agent", "")
    )
    _set_session_cookie(response, container, raw_token)
    return {"authenticated": True, "csrf_token": session.csrf_token}


@router.get("/session")
def auth_session(context: AuthContext = Depends(require_admin)):
    return {
        "authenticated": True,
        "csrf_token": context.session.csrf_token,
    }


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    container.auth_service.logout(context.raw_token)
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        secure=container.settings.secure_cookies,
        httponly=True,
        samesite="strict",
    )
    return {"ok": True}


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    container.auth_service.change_password(payload.current_password, payload.new_password)
    raw_token, session = container.auth_service.create_new_session(
        user_agent=request.headers.get("user-agent", "")
    )
    _set_session_cookie(response, container, raw_token)
    return {"authenticated": True, "csrf_token": session.csrf_token}
