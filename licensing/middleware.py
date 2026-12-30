"""Блокирует торговые API, пока лицензия не активна."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from licensing.api import PUBLIC_LICENSE_PATHS
from licensing.gate import license_gate

_OPEN_PREFIXES = ("/static", "/assets")
_OPEN_PATHS = {
    "/",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/favicon.svg",
    "/icons.svg",
    "/api/version",
}


class LicenseMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if path in _OPEN_PATHS or path in PUBLIC_LICENSE_PATHS:
            return await call_next(request)
        if any(path.startswith(prefix) for prefix in _OPEN_PREFIXES):
            return await call_next(request)
        if path.startswith("/api/") and not license_gate.refresh().active:
            status = license_gate.status()
            return JSONResponse(
                status_code=403,
                content={
                    "detail": status.detail or "Требуется активация лицензии",
                    "license": status.to_dict(),
                },
            )
        return await call_next(request)
