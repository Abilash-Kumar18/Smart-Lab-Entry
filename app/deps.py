"""FastAPI dependencies: staff sessions, RBAC, CSRF, and lab scope helpers."""

from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import Lab, StaffLab, StaffUser
from app.security import check_csrf, load_session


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


def require_roles_csrf(*roles: str):
    """Enforce authentication, role membership, AND CSRF token on mutations."""

    def _dep(request: Request, staff: StaffUser = Depends(require_staff)) -> StaffUser:
        if staff.role not in roles:
            raise ApiError(403, "forbidden", "You do not have access to this")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            token = request.headers.get("x-csrf-token")
            expected = getattr(staff, "csrf_token", None)
            if not check_csrf(token, expected):
                raise ApiError(403, "csrf_failed", "Invalid or missing CSRF token")
        return staff

    return _dep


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
    # HOD: every lab in their department (read-only).
    if staff.department_id is None:
        return []
    return list(
        db.scalars(select(Lab.id).where(Lab.department_id == staff.department_id)).all()
    )


def assert_lab_visible(db: Session, staff: StaffUser, lab_id: int) -> None:
    allowed = visible_lab_ids(db, staff)
    if allowed is not None and lab_id not in allowed:
        raise ApiError(403, "forbidden", "You do not have access to this lab")
