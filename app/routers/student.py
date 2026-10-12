"""Student-facing routes: entry form, context, autofill and entry creation."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.deps import DeviceContext, device_context, resolve_device
from app.errors import ApiError
from app.models import Lab
from app.schemas import EntryCreate
from app.security import client_ip, rate_limiter
from app.services import entries as entries_service
from app.services import students as students_service
from app.services import systems as systems_service
from app.templating import templates
from app.timeutil import now

router = APIRouter()


def _set_device_cookies(response: Response, pc_token: str | None, lab_code: str | None) -> None:
    if pc_token:
        response.set_cookie(
            settings.pc_cookie,
            pc_token,
            max_age=settings.device_cookie_max_age,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
    if lab_code:
        response.set_cookie(
            settings.lab_cookie,
            lab_code,
            max_age=settings.device_cookie_max_age,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )


def _rate_key(request: Request, bucket: str) -> str:
    device = request.cookies.get(settings.device_cookie)
    if not device:
        device = request.cookies.get(settings.pc_cookie) or "anon"
    return f"{bucket}:{device}"


def _limit_or_429(request: Request, bucket: str, limit: int) -> None:
    if not rate_limiter.allow(_rate_key(request, bucket), limit):
        raise ApiError(429, "rate_limited", "Too many requests, please wait a moment")


@router.get("/")
def entry_form(request: Request, db: Session = Depends(get_db)) -> Response:
    pc_code = request.query_params.get("s")
    lab_code = request.query_params.get("l")

    pc_token: str | None = None
    new_lab_code: str | None = None
    should_redirect = False

    if pc_code:
        system = systems_service.find_by_token(db, pc_code)
        if system is not None and system.active:
            pc_token = system.token_hash
            should_redirect = True

    if lab_code:
        lab = db.scalar(select(Lab).where(Lab.code == lab_code, Lab.active.is_(True)))
        if lab is not None:
            new_lab_code = lab.code
            should_redirect = True

    device_cookie = request.cookies.get(settings.device_cookie)
    fresh_device = device_cookie or secrets.token_urlsafe(16)

    if should_redirect:
        response: Response = RedirectResponse("/", status_code=303)
    else:
        ctx = resolve_device(request, db)
        labs = [
            {"id": lab.id, "code": lab.code, "name": lab.name}
            for lab in db.scalars(
                select(Lab).where(Lab.active.is_(True)).order_by(Lab.name)
            ).all()
        ]
        response = templates.TemplateResponse(
            request,
            "student_entry.html",
            {
                "ctx": ctx,
                "labs": labs,
                "server_date": now().date().isoformat(),
            },
        )

    if not device_cookie:
        response.set_cookie(
            settings.device_cookie,
            fresh_device,
            max_age=settings.device_cookie_max_age,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
    _set_device_cookies(response, pc_token, new_lab_code)
    return response


@router.get("/api/context")
def context(ctx: DeviceContext = Depends(device_context), db: Session = Depends(get_db)) -> dict:
    labs = []
    if ctx.lab is None:
        labs = [
            {"id": lab.id, "code": lab.code, "name": lab.name}
            for lab in db.scalars(select(Lab).where(Lab.active.is_(True)).order_by(Lab.name)).all()
        ]
    moment = now()
    return {
        "lab_code": ctx.lab_code,
        "lab_name": ctx.lab_name,
        "system_number": ctx.system_number,
        "is_laptop": ctx.is_laptop,
        "opens_at": ctx.opens_at,
        "closes_at": ctx.closes_at,
        "server_time": moment.strftime("%H:%M"),
        "server_date": moment.date().isoformat(),
        "labs": labs,
    }


@router.get("/api/students/{register_number}")
def autofill(
    register_number: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    _limit_or_429(request, "autofill", settings.autofill_rate)
    return students_service.lookup(db, register_number)


@router.post("/api/entries")
def create_entry(
    payload: EntryCreate,
    request: Request,
    ctx: DeviceContext = Depends(device_context),
    db: Session = Depends(get_db),
) -> JSONResponse:
    _limit_or_429(request, "submit", settings.submit_rate)
    entry = entries_service.create_entry(db, ctx, payload, client_ip(request))
    db.commit()
    return JSONResponse(status_code=201, content=entries_service.serialize(entry))
