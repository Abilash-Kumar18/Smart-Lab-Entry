"""Entry creation and querying (FR-1 to FR-8)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.deps import DeviceContext
from app.errors import ApiError
from app.models import Department, Entry, Lab, Student, System
from app.schemas import EntryCreate
from app.timeutil import combine, day_bounds, today

EXCLUSION_SQLSTATE = "23P01"
UNIQUE_SQLSTATE = "23505"
# PostgreSQL aborts one transaction with a deadlock when two concurrent
# inserts race on shared exclusion-constraint locks (SQLSTATE 40P01). Both
# transactions are overlapping by definition; treat it as the same conflict,
# never a 500.
DEADLOCK_SQLSTATE = "40P01"


def _conflict_error(exc: IntegrityError) -> ApiError | None:
    sqlstate = getattr(exc.orig, "sqlstate", None)
    if sqlstate in (EXCLUSION_SQLSTATE, DEADLOCK_SQLSTATE):
        return ApiError(
            409,
            "overlap",
            "You already have a lab entry that overlaps this time",
        )
    return None


def _student_or_404(db: Session, register_number: str) -> Student:
    student = db.get(Student, register_number)
    if student is None or not student.active:
        raise ApiError(404, "unknown_student", "That register number is not on the student list")
    return student


def _resolve_lab(db: Session, ctx: DeviceContext, lab_code: str | None) -> Lab:
    if ctx.lab is not None:
        return ctx.lab
    if lab_code:
        lab = db.scalar(select(Lab).where(Lab.code == lab_code, Lab.active.is_(True)))
        if lab is None:
            raise ApiError(422, "unknown_lab", "That lab code is not recognised")
        return lab
    raise ApiError(422, "lab_required", "Please pick a lab")


def validate_window(
    lab: Lab, in_time: str, out_time: str, date: dt.date | None = None
) -> tuple[dt.datetime, dt.datetime]:
    date = date or today()
    starts_at = combine(date, in_time)
    ends_at = combine(date, out_time)
    if ends_at <= starts_at:
        raise ApiError(422, "bad_times", "Out time must be after in time")
    if starts_at.time() < lab.opens_at or ends_at.time() > lab.closes_at:
        raise ApiError(
            422,
            "outside_lab_hours",
            f"This lab is open {lab.opens_at.strftime('%H:%M')}-{lab.closes_at.strftime('%H:%M')}",
        )
    return starts_at, ends_at


def create_entry(
    db: Session,
    ctx: DeviceContext,
    payload: EntryCreate,
    source_ip: str | None,
) -> Entry:
    if ctx.pc_cookie_present and not ctx.pc_cookie_valid:
        raise ApiError(403, "invalid_pc_code", "This PC's code is no longer valid")

    student = _student_or_404(db, payload.register_number)
    department = db.get(Department, student.department_id)
    lab = _resolve_lab(db, ctx, payload.lab_code)

    system_id: int | None = None
    if ctx.system_id is not None:
        system = db.get(System, ctx.system_id)
        if system is None or not system.active:
            raise ApiError(403, "invalid_pc_code", "This PC's code is no longer valid")
        system_id = system.id

    starts_at, ends_at = validate_window(lab, payload.in_time, payload.out_time)

    entry = Entry(
        register_number=student.register_number,
        student_name=student.name,
        department_id=department.id if department else student.department_id,
        student_year=student.year,
        lab_id=lab.id,
        system_id=system_id,
        starts_at=starts_at,
        ends_at=ends_at,
        status="active",
        source_ip=source_ip,
    )
    db.add(entry)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        error = _conflict_error(exc)
        if error is not None:
            raise error from exc
        raise
    return entry


def base_entry_query() -> Select:
    return select(Entry).options(
        joinedload(Entry.lab), joinedload(Entry.system), joinedload(Entry.department)
    )


def apply_filters(
    stmt: Select,
    *,
    lab_ids: list[int] | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    lab_id: int | None = None,
    system_id: int | None = None,
    department_id: int | None = None,
    year: int | None = None,
    register_number: str | None = None,
    status: str | None = None,
) -> Select:
    if lab_ids is not None:
        if not lab_ids:
            return stmt.where(False)
        stmt = stmt.where(Entry.lab_id.in_(lab_ids))
    if date_from is not None:
        start, _ = day_bounds(date_from)
        stmt = stmt.where(Entry.starts_at >= start)
    if date_to is not None:
        _, end = day_bounds(date_to)
        stmt = stmt.where(Entry.starts_at < end)
    if lab_id is not None:
        stmt = stmt.where(Entry.lab_id == lab_id)
    if system_id is not None:
        stmt = stmt.where(Entry.system_id == system_id)
    if department_id is not None:
        stmt = stmt.where(Entry.department_id == department_id)
    if year is not None:
        stmt = stmt.where(Entry.student_year == year)
    if register_number:
        stmt = stmt.where(Entry.register_number == register_number.strip().upper())
    stmt = stmt.where(Entry.status == status) if status else stmt.where(Entry.status == "active")
    return stmt


def query_entries(
    db: Session,
    *,
    lab_ids: list[int] | None,
    page: int = 1,
    page_size: int = 50,
    **filters,
) -> tuple[list[Entry], int]:
    stmt = apply_filters(base_entry_query(), lab_ids=lab_ids, **filters)
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = db.scalar(count_stmt) or 0
    page = max(page, 1)
    rows = db.scalars(
        stmt.order_by(Entry.starts_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return list(rows), int(total)


def serialize(entry: Entry) -> dict:
    return {
        "id": entry.id,
        "register_number": entry.register_number,
        "student_name": entry.student_name,
        "department_id": entry.department_id,
        "student_year": entry.student_year,
        "lab_id": entry.lab_id,
        "lab_name": entry.lab.name if entry.lab else None,
        "department_name": entry.department.name if entry.department else None,
        "system_id": entry.system_id,
        "system_number": entry.system.system_number if entry.system else "Laptop",
        "starts_at": entry.starts_at.isoformat(),
        "ends_at": entry.ends_at.isoformat(),
        "status": entry.status,
    }
