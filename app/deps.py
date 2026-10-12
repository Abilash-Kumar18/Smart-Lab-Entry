"""FastAPI dependencies: sessions, roles, device context and scope helpers."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import Lab, StaffLab, StaffUser, System
from app.security import check_csrf, load_session


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Staff auth
# --------------------------------------------------------------------------- #
def current_staff(request: Request, db: Session = Depends(get_db)) -> StaffUser | None:
    token = request.cookies.get(settings.session_cookie)
    if not token:
        return None
    data = load_session(token)
    if not data:
        return None
    staff = db.get(StaffUser, data.get("sid"))
    if staff is None or not staff.active:
        return None
    staff.csrf_token = data.get("csrf")  # type: ignore[attr-defined]
    return staff


def require_staff(staff: StaffUser | None = Depends(current_staff)) -> StaffUser:
    if staff is None:
        raise ApiError(401, "not_authenticated", "Please sign in")
    return staff


def require_roles(*roles: str):
    def _dep(staff: StaffUser = Depends(require_staff)) -> StaffUser:
        if staff.role not in roles:
            raise ApiError(403, "forbidden", "You do not have access to this")
        return staff

    return _dep


def csrf_guard(request: Request, staff: StaffUser = Depends(require_staff)) -> StaffUser:
    """Require a valid X-CSRF-Token on every mutating staff/admin request."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        token = request.headers.get("x-csrf-token")
        expected = getattr(staff, "csrf_token", None)
        if not check_csrf(token, expected):
            raise ApiError(403, "csrf_failed", "Invalid or missing CSRF token")
    return staff


# --------------------------------------------------------------------------- #
# Device / lab context
# --------------------------------------------------------------------------- #
@dataclass
class DeviceContext:
    lab_id: int | None = None
    lab_code: str | None = None
    lab_name: str | None = None
    opens_at: str | None = None
    closes_at: str | None = None
    system_id: int | None = None
    system_number: str | None = None
    pc_cookie_present: bool = False
    pc_cookie_valid: bool = False
    lab_from_cookie: bool = False
    lab: Lab | None = field(default=None, repr=False)

    @property
    def is_laptop(self) -> bool:
        return self.system_id is None


def _lab_from(system: System) -> Lab:
    return system.lab


def resolve_device(request: Request, db: Session) -> DeviceContext:
    """Work out which system and lab a request is coming from.

    The PC cookie stores the SHA-256 of the PC code (never the raw code), so the
    raw code exists only in the startup link.
    """
    ctx = DeviceContext()

    pc_token = request.cookies.get(settings.pc_cookie)
    if pc_token:
        ctx.pc_cookie_present = True
        system = db.scalar(
            select(System).where(System.token_hash == pc_token, System.active.is_(True))
        )
        if system is not None:
            ctx.pc_cookie_valid = True
            ctx.system_id = system.id
            ctx.system_number = system.system_number
            lab = _lab_from(system)
            if lab is not None:
                ctx.lab = lab
                ctx.lab_id = lab.id
                ctx.lab_code = lab.code
                ctx.lab_name = lab.name
                ctx.opens_at = lab.opens_at.strftime("%H:%M")
                ctx.closes_at = lab.closes_at.strftime("%H:%M")
            return ctx

    lab_code = request.cookies.get(settings.lab_cookie)
    if lab_code:
        lab = db.scalar(select(Lab).where(Lab.code == lab_code, Lab.active.is_(True)))
        if lab is not None:
            ctx.lab = lab
            ctx.lab_id = lab.id
            ctx.lab_code = lab.code
            ctx.lab_name = lab.name
            ctx.opens_at = lab.opens_at.strftime("%H:%M")
            ctx.closes_at = lab.closes_at.strftime("%H:%M")
            ctx.lab_from_cookie = True
    return ctx


def device_context(request: Request, db: Session = Depends(get_db)) -> DeviceContext:
    return resolve_device(request, db)


# --------------------------------------------------------------------------- #
# Scope
# --------------------------------------------------------------------------- #
def visible_lab_ids(db: Session, staff: StaffUser) -> list[int] | None:
    """Return the lab ids a staff member may see, or None for all labs."""
    if staff.role == "it_admin":
        return None
    if staff.role == "lab_incharge":
        return list(
            db.scalars(select(StaffLab.lab_id).where(StaffLab.staff_id == staff.id)).all()
        )
    # HOD: every lab in their department.
    if staff.department_id is None:
        return []
    return list(
        db.scalars(
            select(Lab.id).where(Lab.department_id == staff.department_id)
        ).all()
    )


def assert_lab_visible(db: Session, staff: StaffUser, lab_id: int) -> None:
    allowed = visible_lab_ids(db, staff)
    if allowed is not None and lab_id not in allowed:
        raise ApiError(403, "forbidden", "You do not have access to this lab")
