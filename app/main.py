"""FastAPI application entrypoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.errors import register_error_handlers
from app.middleware import AllowListMiddleware, SecurityHeadersMiddleware
from app.routers import admin, health, staff, student
from app.templating import BASE_DIR, templates

app = FastAPI(
    title=settings.app_name,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Middleware is applied outermost-first.
app.add_middleware(AllowListMiddleware)
app.add_middleware(SecurityHeadersMiddleware)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

templates.env.globals["app_name"] = settings.app_name

app.include_router(health.router)
app.include_router(student.router)
app.include_router(staff.router)
app.include_router(admin.router)

register_error_handlers(app)
