from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request, Response

from .config import Settings
from .database import Database
from .errors import AppError
from .security import AuthService, CSRF_HEADER_NAME, SESSION_COOKIE_NAME, SessionInfo


@dataclass(slots=True)
class AuthContext:
    session: SessionInfo
    raw_token: str


def get_container(request: Request):
    return request.app.state.container


def _set_session_cookie(response: Response, container, raw_token: str) -> None:
    settings: Settings = container.settings
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=settings.session_idle_minutes * 60,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
        path="/",
    )


def require_admin(request: Request, response: Response) -> AuthContext:
    container = get_container(request)
    raw_token = request.cookies.get(SESSION_COOKIE_NAME)
    session = container.auth_service.authenticate(raw_token)
    if session is None:
        raise AppError(401, "AUTH_REQUIRED", "请先登录管理后台")
    _set_session_cookie(response, container, raw_token)
    return AuthContext(session=session, raw_token=raw_token)


def require_admin_write(request: Request, response: Response) -> AuthContext:
    context = require_admin(request, response)
    candidate = request.headers.get(CSRF_HEADER_NAME)
    container = get_container(request)
    container.auth_service.validate_csrf(context.session, candidate)
    return context


def get_db(request: Request) -> Database:
    return get_container(request).db


def get_settings(request: Request) -> Settings:
    return get_container(request).settings
