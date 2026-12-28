"""Student-facing routes (fixed URL, numeric PC number, period slot checkboxes)."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.schemas import EntryCreate
from app.security import client_ip, rate_limiter
from app.services import entries as entries_service
from app.services import students as students_service
from app.services import systems as systems_service
from app.templating import templates
from app.timeutil import fmt_time, now, slot_defaults_and_open

router = APIRouter()


def _rate_key(request: Request, bucket: str) -> str:
    device = request.cookies.get(settings.device_cookie) or "anon"
    return f"{bucket}:{device}"


def _limit_or_429(request: Request, bucket: str, limit: int) -> None:
    if not rate_limiter.allow(_rate_key(request, bucket), limit):
        raise ApiError(429, "rate_limited", "Too many requests, please wait a moment")


def _serialize_slot(slot) -> dict:
    return {
        "id": slot.id,
        "code": slot.code,
        "label": slot.label,
        "starts_at": fmt_time(slot.starts_at),
        "ends_at": fmt_time(slot.ends_at),
    }


def _build_context(db: Session) -> dict:
    moment = now()
    default_slots, accepting = slot_defaults_and_open(moment)
    slots = [_serialize_slot(s) for s in entries_service.list_active_slots(db)]
    return {
        "server_time": moment.strftime("%H:%M"),
        "server_date": moment.date().isoformat(),
        "accepting_entries": accepting,
        "closes_at": settings.entry_closes_at,
        "morning_cutoff": settings.morning_cutoff,
        "afternoon_start": settings.afternoon_start,
        "time_slots": slots,
        "default_slots": default_slots,
    }


@router.get("/")
def entry_form(request: Request, db: Session = Depends(get_db)) -> Response:
    ctx = _build_context(db)
    device_cookie = request.cookies.get(settings.device_cookie)
    response = templates.TemplateResponse(request, "student_entry.html", {"ctx": ctx})
    if not device_cookie:
        response.set_cookie(
            settings.device_cookie,
            secrets.token_urlsafe(16),
            max_age=settings.device_cookie_max_age,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
    return response


@router.get("/api/context")
def context(db: Session = Depends(get_db)) -> dict:
    return _build_context(db)


@router.get("/api/students/{register_number}")
def autofill(
    register_number: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    _limit_or_429(request, "autofill", settings.autofill_rate)
    return students_service.lookup(db, register_number)


@router.get("/api/systems/{system_number}")
def lookup_system(
    system_number: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    _limit_or_429(request, "pc_lookup", settings.pc_lookup_rate)
    return systems_service.public_info(db, system_number)


@router.post("/api/entries")
def create_entries(
    payload: EntryCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    _limit_or_429(request, "submit", settings.submit_rate)
    created = entries_service.create_entries(db, payload, client_ip(request))
    db.commit()
    return JSONResponse(
        status_code=201,
        content={"entries": [entries_service.serialize(e) for e in created]},
    )
