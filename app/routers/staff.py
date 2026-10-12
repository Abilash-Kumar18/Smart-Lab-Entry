"""Staff routes: login, entries, filters, export, live, conflicts, edit, cancel."""

from __future__ import annotations

import csv
import datetime as dt
import io

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.deps import (
    assert_lab_visible,
    csrf_guard,
    current_staff,
    require_roles,
    require_staff,
    visible_lab_ids,
)
from app.errors import ApiError
from app.models import Entry, Lab, StaffUser, System
from app.schemas import EntryUpdate, ReasonIn
from app.security import (
    check_csrf,
    client_ip,
    make_session,
    new_csrf_token,
    verify_password,
)
from app.services import audit as audit_service
from app.services import entries as entries_service
from app.services import reports as reports_service
from app.templating import templates
from app.timeutil import parse_date, tz
from app.timeutil import today as tz_today

router = APIRouter()
EXCLUSION_SQLSTATE = "23P01"
DEADLOCK_SQLSTATE = "40P01"


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


# --------------------------------------------------------------------------- #
# Login / logout
# --------------------------------------------------------------------------- #
@router.get("/staff/login")
def login_page(request: Request, staff: StaffUser | None = Depends(current_staff)) -> Response:
    if staff is not None:
        return RedirectResponse("/staff/entries", status_code=303)
    return templates.TemplateResponse(
        request, "staff_login.html", {"error": None, "next": request.query_params.get("next")}
    )


@router.post("/staff/login")
async def login_submit(request: Request, db: Session = Depends(get_db)) -> Response:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        data = await request.json()
    else:
        data = dict(await request.form())
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))

    staff = db.scalar(select(StaffUser).where(StaffUser.username == username))
    if staff is None or not staff.active or not verify_password(staff.password_hash, password):
        if _wants_json(request):
            raise ApiError(401, "bad_credentials", "Wrong username or password")
        return templates.TemplateResponse(
            request,
            "staff_login.html",
            {"error": "Wrong username or password", "next": data.get("next")},
            status_code=401,
        )

    csrf = new_csrf_token()
    staff.last_login_at = dt.datetime.now(dt.UTC)
    audit_service.record(
        db, staff=staff, action="login", source_ip=client_ip(request)
    )
    db.commit()

    if _wants_json(request):
        response: Response = JSONResponse({"staff": {"id": staff.id, "role": staff.role}})
    else:
        target = data.get("next") or "/staff/entries"
        if not str(target).startswith("/"):
            target = "/staff/entries"
        response = RedirectResponse(target, status_code=303)
    response.set_cookie(
        settings.session_cookie,
        make_session(staff.id, staff.role, csrf),
        max_age=settings.session_max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        "lr_csrf",
        csrf,
        max_age=settings.session_max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return response


@router.post("/staff/logout")
def logout(request: Request, staff: StaffUser = Depends(require_staff)) -> Response:
    token = request.headers.get("x-csrf-token")
    expected = getattr(staff, "csrf_token", None)
    if not check_csrf(token, expected):
        raise ApiError(403, "csrf_failed", "Invalid or missing CSRF token")
    if _wants_json(request):
        response: Response = JSONResponse({"ok": True})
    else:
        response = RedirectResponse("/staff/login", status_code=303)
    response.delete_cookie(settings.session_cookie, path="/")
    response.delete_cookie("lr_csrf", path="/")
    return response


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _filter_args(request: Request) -> dict:
    q = request.query_params
    lab_id = q.get("lab_id")
    system_id = q.get("system_id")
    department_id = q.get("department_id")
    year = q.get("year")
    return {
        "date_from": parse_date(q.get("date_from"), tz_today()),
        "date_to": parse_date(q.get("date_to"), tz_today()),
        "lab_id": int(lab_id) if lab_id else None,
        "system_id": int(system_id) if system_id else None,
        "department_id": int(department_id) if department_id else None,
        "year": int(year) if year else None,
        "register_number": q.get("register_number") or None,
        "status": q.get("status") or None,
    }


def _page_args(request: Request) -> tuple[int, int]:
    q = request.query_params
    try:
        page = max(int(q.get("page", 1)), 1)
    except ValueError:
        page = 1
    try:
        size = int(q.get("page_size", settings.page_size_default))
    except ValueError:
        size = settings.page_size_default
    return page, min(max(size, 1), settings.page_size_max)


# --------------------------------------------------------------------------- #
# Entries page + API
# --------------------------------------------------------------------------- #
@router.get("/staff/entries")
def entries_page(request: Request, staff: StaffUser = Depends(require_staff)) -> Response:
    return templates.TemplateResponse(request, "staff_entries.html", {"staff": staff})


@router.get("/api/staff/entries")
def entries_api(
    request: Request,
    staff: StaffUser = Depends(require_staff),
    db: Session = Depends(get_db),
) -> dict:
    lab_ids = visible_lab_ids(db, staff)
    page, size = _page_args(request)
    rows, total = entries_service.query_entries(
        db, lab_ids=lab_ids, page=page, page_size=size, **_filter_args(request)
    )
    return {
        "items": [entries_service.serialize(e) for e in rows],
        "total": total,
        "page": page,
        "page_size": size,
    }


@router.get("/api/staff/entries/export.csv")
def entries_export(
    request: Request,
    staff: StaffUser = Depends(require_staff),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    lab_ids = visible_lab_ids(db, staff)
    # Fetch every matching row (not just one page) for the export.
    all_rows, _ = entries_service.query_entries(
        db, lab_ids=lab_ids, page=1, page_size=100000, **_filter_args(request)
    )

    def stream():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "Sno",
                "Register number",
                "Name",
                "Department",
                "Year",
                "Lab",
                "System",
                "In time",
                "Out time",
                "Status",
            ]
        )
        for e in all_rows:
            writer.writerow(
                [
                    e.id,
                    e.register_number,
                    e.student_name,
                    e.department.name if e.department else "",
                    e.student_year,
                    e.lab.name if e.lab else "",
                    e.system.system_number if e.system else "Laptop",
                    e.starts_at.astimezone(tz()).strftime("%Y-%m-%d %H:%M"),
                    e.ends_at.astimezone(tz()).strftime("%Y-%m-%d %H:%M"),
                    e.status,
                ]
            )
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)

    filename = f"entries-{tz_today().isoformat()}.csv"
    return StreamingResponse(
        stream(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/staff/systems/{system_id}/history")
def system_history(
    system_id: int,
    request: Request,
    staff: StaffUser = Depends(require_staff),
    db: Session = Depends(get_db),
) -> dict:
    system = db.get(System, system_id)
    if system is None:
        raise ApiError(404, "unknown_system", "System not found")
    assert_lab_visible(db, staff, system.lab_id)
    page, size = _page_args(request)
    lab_ids = visible_lab_ids(db, staff)
    rows, total = entries_service.query_entries(
        db, lab_ids=lab_ids, page=page, page_size=size, system_id=system_id, status=None
    )
    return {
        "system_id": system_id,
        "system_number": system.system_number,
        "items": [entries_service.serialize(e) for e in rows],
        "total": total,
    }


@router.get("/api/staff/live")
def live(
    staff: StaffUser = Depends(require_roles("lab_incharge", "it_admin")),
    db: Session = Depends(get_db),
) -> dict:
    lab_ids = visible_lab_ids(db, staff)
    rows = reports_service.live_now(db, lab_ids)
    grouped: dict[int, dict] = {}
    for entry in rows:
        bucket = grouped.setdefault(
            entry.lab_id,
            {"lab_id": entry.lab_id, "lab_name": entry.lab.name if entry.lab else "", "entries": []},
        )
        bucket["entries"].append(entries_service.serialize(entry))
    return {"generated_at": dt.datetime.now(tz()).isoformat(), "labs": list(grouped.values())}


@router.get("/api/staff/conflicts")
def conflicts(
    staff: StaffUser = Depends(require_roles("lab_incharge", "it_admin")),
    db: Session = Depends(get_db),
) -> dict:
    lab_ids = visible_lab_ids(db, staff)
    rows = reports_service.conflicts(db, lab_ids)
    return {"count": len(rows), "items": rows}


# --------------------------------------------------------------------------- #
# Edit / cancel
# --------------------------------------------------------------------------- #
@router.patch("/api/staff/entries/{entry_id}")
def edit_entry(
    entry_id: int,
    payload: EntryUpdate,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise ApiError(404, "unknown_entry", "Entry not found")
    assert_lab_visible(db, staff, entry.lab_id)

    lab = db.get(Lab, entry.lab_id)
    changes: dict = {}
    date = entry.starts_at.astimezone(tz()).date()

    in_time = payload.in_time or entry.starts_at.astimezone(tz()).strftime("%H:%M")
    out_time = payload.out_time or entry.ends_at.astimezone(tz()).strftime("%H:%M")
    if payload.in_time or payload.out_time:
        starts_at, ends_at = entries_service.validate_window(lab, in_time, out_time, date)
        changes["starts_at"] = starts_at.isoformat()
        entry.starts_at = starts_at
        entry.ends_at = ends_at

    if payload.system_id is not None:
        system = db.get(System, payload.system_id)
        if system is None or system.lab_id != entry.lab_id:
            raise ApiError(422, "bad_system", "That system is not in this lab")
        changes["system_id"] = {"from": entry.system_id, "to": system.id}
        entry.system_id = system.id

    entry.updated_at = dt.datetime.now(dt.UTC)
    audit_service.record(
        db,
        staff=staff,
        action="edit_entry",
        entry_id=entry.id,
        reason=payload.reason,
        details=changes,
        source_ip=client_ip(request),
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if sqlstate in (EXCLUSION_SQLSTATE, DEADLOCK_SQLSTATE):
            raise ApiError(409, "overlap", "This change overlaps another entry for the student") from exc
        raise
    db.refresh(entry)
    return entries_service.serialize(entry)


@router.post("/api/staff/entries/{entry_id}/cancel")
def cancel_entry(
    entry_id: int,
    payload: ReasonIn,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise ApiError(404, "unknown_entry", "Entry not found")
    assert_lab_visible(db, staff, entry.lab_id)
    if entry.status == "cancelled":
        raise ApiError(409, "already_cancelled", "This entry is already cancelled")
    entry.status = "cancelled"
    entry.updated_at = dt.datetime.now(dt.UTC)
    audit_service.record(
        db,
        staff=staff,
        action="cancel_entry",
        entry_id=entry.id,
        reason=payload.reason,
        source_ip=client_ip(request),
    )
    db.commit()
    db.refresh(entry)
    return entries_service.serialize(entry)


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
@router.get("/api/staff/reports/summary")
def summary(
    request: Request,
    dimension: str = Query("lab"),
    staff: StaffUser = Depends(require_roles("hod", "it_admin")),
    db: Session = Depends(get_db),
) -> dict:
    q = request.query_params
    lab_ids = visible_lab_ids(db, staff)
    return {
        "dimension": dimension,
        "date_from": q.get("date_from") or q.get("from"),
        "date_to": q.get("date_to") or q.get("to"),
        "rows": reports_service.summary(
            db,
            dimension=dimension,
            date_from=parse_date(q.get("from") or q.get("date_from")),
            date_to=parse_date(q.get("to") or q.get("date_to")),
            lab_ids=lab_ids,
        ),
    }


@router.get("/staff/live")
def live_page(request: Request, staff: StaffUser = Depends(require_staff)) -> Response:
    return templates.TemplateResponse(request, "staff_live.html", {"staff": staff})


@router.get("/staff/conflicts")
def conflicts_page(request: Request, staff: StaffUser = Depends(require_staff)) -> Response:
    return templates.TemplateResponse(request, "staff_conflicts.html", {"staff": staff})


@router.get("/staff/summary")
def summary_page(request: Request, staff: StaffUser = Depends(require_staff)) -> Response:
    return templates.TemplateResponse(request, "staff_summary.html", {"staff": staff})
