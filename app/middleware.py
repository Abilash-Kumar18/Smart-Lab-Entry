"""Allow-list and security-header middleware."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.security import client_ip, is_allowed

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    ),
}


class AllowListMiddleware(BaseHTTPMiddleware):
    """Every route, including /healthz, is reachable only from ALLOWED_NETS."""

    async def dispatch(self, request: Request, call_next):
        ip = client_ip(request)
        if not is_allowed(ip):
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "forbidden_network",
                        "message": "This service is only available on the college network",
                    }
                },
            )
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        return response
