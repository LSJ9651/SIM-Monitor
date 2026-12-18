from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api import accounts, auth, dashboard, history, notifications, onboarding, scheduler as scheduler_api, system
from .config import Settings
from .container import build_container
from .errors import AppError
from .logging_config import configure_logging
from .telecom.auth import TelecomAuthSession
from .telecom.client import TelecomClient

logger = logging.getLogger("sim_monitor.factory")


def create_app(
    settings: Settings | None = None,
    *,
    start_scheduler: bool = True,
    query_client_factory: Callable[[], TelecomClient] | None = None,
    onboarding_client_factory: Callable[[], TelecomClient] | None = None,
    auth_factory: Callable[[str], TelecomAuthSession] | None = None,
    scheduler=None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.prepare_directories()
    configure_logging(settings)
    container = build_container(
        settings,
        query_client_factory=query_client_factory,
        onboarding_client_factory=onboarding_client_factory,
        auth_factory=auth_factory,
        scheduler=scheduler,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_scheduler:
            container.scheduler_service.initialize()
        try:
            yield
        finally:
            if start_scheduler:
                container.scheduler_service.shutdown()
            else:
                container.query_manager.shutdown(wait=False)

    app = FastAPI(
        title="SIM-Monitor",
        version=settings.app_version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.container = container

    app.include_router(auth.router)
    app.include_router(dashboard.router)
    app.include_router(accounts.router)
    app.include_router(onboarding.router)
    app.include_router(history.router)
    app.include_router(scheduler_api.router)
    app.include_router(notifications.router)
    app.include_router(system.router)

    @app.get("/health")
    def health():
        return {"status": "ok", "version": settings.app_version}

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'; font-src 'self' data:; object-src 'none'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
        )
        if request.url.path.startswith("/api") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "VALIDATION_ERROR", "message": "请求参数格式无效"}},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else "请求失败"
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": detail}},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        logger.error("Unhandled error on %s: %s", request.url.path, type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "INTERNAL_ERROR", "message": "服务器内部错误"}},
        )

    frontend_dist = Path(settings.frontend_dist)
    assets_dir = frontend_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        dist = frontend_dist.resolve()
        if full_path:
            candidate = (dist / full_path).resolve()
            try:
                candidate.relative_to(dist)
            except ValueError:
                raise StarletteHTTPException(status_code=404, detail="Not Found")
            if candidate.is_file():
                return FileResponse(candidate)
        index = dist / "index.html"
        if index.is_file():
            return FileResponse(index, media_type="text/html")
        return JSONResponse(
            status_code=503,
            content={"error": {"code": "FRONTEND_NOT_BUILT", "message": "前端尚未构建，请先执行 npm run build"}},
        )

    return app
