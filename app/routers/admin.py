"""Admin routes (IT admin only): students, labs, systems, staff, audit log."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.deps import csrf_guard, hash_token, require_roles
from app.errors import ApiError
from app.models import (
    AuditLog,
    Department,
    Lab,
    StaffLab,
    StaffUser,
    Student,
    System,
)
from app.schemas import (
    GlossaryStudentIn,
    LabIn,
    LabUpdate,
    StaffIn,
    StaffUpdate,
    SystemIn,
    SystemUpdate,
)
from app.security import client_ip, hash_password
from app.services import audit as audit_service
from app.services import students as students_service
from app.services import systems as systems_service
from app.templating import templates

router = APIRouter()
admin_only = require_roles("it_admin")


# --------------------------------------------------------------------------- #
# Serialisers
# --------------------------------------------------------------------------- #
def _lab_dict(lab: Lab) -> dict:
    return {
        "id": lab.id,
        "code": lab.code,
        "name": lab.name,
        "department_id": lab.department_id,
        "opens_at": lab.opens_at.strftime("%H:%M"),
        "closes_at": lab.closes_at.strftime("%H:%M"),
        "active": lab.active,
    }


def _system_dict(system: System) -> dict:
    return {
        "id": system.id,
        "lab_id": system.lab_id,
        "system_number": system.system_number,
        "active": system.active,
    }


def _staff_dict(db: Session, staff: StaffUser) -> dict:
    labs = list(
        db.scalars(select(StaffLab.lab_id).where(StaffLab.staff_id == staff.id)).all()
    )
    return {
        "id": staff.id,
        "username": staff.username,
        "name": staff.name,
        "role": staff.role,
        "department_id": staff.department_id,
        "active": staff.active,
        "lab_ids": labs,
    }


def _department_by_code(db: Session, code: str | None) -> Department | None:
    if not code:
        return None
    dept = db.scalar(select(Department).where(func.upper(Department.code) == code.upper()))
    if dept is None:
        raise ApiError(422, "unknown_department", f"Unknown department code '{code}'")
    return dept


def _as_time(value: str) -> dt.time:
    """Parse a validated HH:MM string into a datetime.time for the Time column."""
    return dt.time.fromisoformat(value)


def _page_args(request: Request) -> tuple[int, int]:
    q = request.query_params
    try:
        page = max(int(q.get("page", 1)), 1)
    except ValueError:
        page = 1
    try:
        size = min(max(int(q.get("page_size", settings.page_size_default)), 1), settings.page_size_max)
    except ValueError:
        size = settings.page_size_default
    return page, size


# --------------------------------------------------------------------------- #
# Admin page
# --------------------------------------------------------------------------- #
@router.get("/staff/admin")
def admin_page(request: Request, staff: StaffUser = Depends(admin_only)) -> Response:
    return templates.TemplateResponse(request, "admin.html", {"staff": staff})


# --------------------------------------------------------------------------- #
# Students
# --------------------------------------------------------------------------- #
@router.get("/api/admin/students")
def list_students(
    request: Request,
    staff: StaffUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> dict:
    q = (request.query_params.get("q") or "").strip().upper()
    stmt = select(Student)
    if q:
        stmt = stmt.where(
            Student.register_number.like(f"%{q}%") | func.upper(Student.name).like(f"%{q}%")
        )
    rows = db.scalars(stmt.order_by(Student.register_number).limit(100)).all()
    departments = {d.id: d for d in db.scalars(select(Department)).all()}
    return {
        "items": [
            {
                "register_number": s.register_number,
                "name": s.name,
                "department_id": s.department_id,
                "department": departments[s.department_id].name if s.department_id in departments else "",
                "year": s.year,
                "active": s.active,
            }
            for s in rows
        ]
    }


@router.post("/api/admin/students/import")
async def import_students(
    request: Request,
    file: UploadFile = File(...),
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    content = await file.read()
    if len(content) > settings.max_import_bytes:
        raise ApiError(422, "file_too_large", "CSV must be under 5 MB")
    result = students_service.import_csv(db, staff, file.filename or "students.csv", content)
    audit_service.record(
        db,
        staff=staff,
        action="import_students",
        details={
            "filename": file.filename,
            "rows_added": result["rows_added"],
            "rows_updated": result["rows_updated"],
            "rows_rejected": result["rows_rejected"],
        },
        source_ip=client_ip(request),
    )
    db.commit()
    return result


@router.post("/api/admin/students")
def create_student(
    payload: GlossaryStudentIn,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    register = payload.register_number.strip().upper().replace(" ", "")
    if db.get(Student, register) is not None:
        raise ApiError(409, "duplicate_student", "That register number already exists")
    dept = _department_by_code(db, payload.department_code)
    student = Student(
        register_number=register,
        name=payload.name.strip(),
        department_id=dept.id,
        year=payload.year,
        active=payload.active,
    )
    db.add(student)
    audit_service.record(
        db, staff=staff, action="add_student", details={"register_number": register},
        source_ip=client_ip(request),
    )
    db.commit()
    return {"register_number": student.register_number}


@router.patch("/api/admin/students/{register_number}")
def update_student(
    register_number: str,
    payload: GlossaryStudentIn,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    student = db.get(Student, register_number.strip().upper())
    if student is None:
        raise ApiError(404, "unknown_student", "Student not found")
    dept = _department_by_code(db, payload.department_code)
    student.name = payload.name.strip()
    student.department_id = dept.id
    student.year = payload.year
    student.active = payload.active
    student.updated_at = dt.datetime.now(dt.UTC)
    audit_service.record(
        db, staff=staff, action="edit_student",
        details={"register_number": student.register_number}, source_ip=client_ip(request),
    )
    db.commit()
    return {"register_number": student.register_number}


# --------------------------------------------------------------------------- #
# Labs
# --------------------------------------------------------------------------- #
@router.get("/api/admin/labs")
def list_labs(
    staff: StaffUser = Depends(admin_only), db: Session = Depends(get_db)
) -> dict:
    rows = db.scalars(select(Lab).order_by(Lab.name)).all()
    return {"items": [_lab_dict(lab) for lab in rows]}


@router.post("/api/admin/labs")
def create_lab(
    payload: LabIn,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    opens_at = _as_time(payload.opens_at)
    closes_at = _as_time(payload.closes_at)
    if closes_at <= opens_at:
        raise ApiError(422, "bad_hours", "Closing time must be after opening time")
    dept = _department_by_code(db, payload.department_code)
    lab = Lab(
        code=payload.code.strip().lower(),
        name=payload.name.strip(),
        department_id=dept.id if dept else None,
        opens_at=opens_at,
        closes_at=closes_at,
        active=payload.active,
    )
    db.add(lab)
    audit_service.record(
        db, staff=staff, action="add_lab", details={"code": lab.code}, source_ip=client_ip(request)
    )
    db.commit()
    return _lab_dict(lab)


@router.patch("/api/admin/labs/{lab_id}")
def update_lab(
    lab_id: int,
    payload: LabUpdate,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    lab = db.get(Lab, lab_id)
    if lab is None:
        raise ApiError(404, "unknown_lab", "Lab not found")
    if payload.name is not None:
        lab.name = payload.name.strip()
    if payload.department_code is not None:
        dept = _department_by_code(db, payload.department_code)
        lab.department_id = dept.id if dept else None
    if payload.opens_at is not None:
        lab.opens_at = _as_time(payload.opens_at)
    if payload.closes_at is not None:
        lab.closes_at = _as_time(payload.closes_at)
    if payload.active is not None:
        lab.active = payload.active
    if lab.closes_at <= lab.opens_at:
        raise ApiError(422, "bad_hours", "Closing time must be after opening time")
    audit_service.record(
        db, staff=staff, action="edit_lab", details={"lab_id": lab.id}, source_ip=client_ip(request)
    )
    db.commit()
    return _lab_dict(lab)


# --------------------------------------------------------------------------- #
# Systems
# --------------------------------------------------------------------------- #
@router.get("/api/admin/systems")
def list_systems(
    request: Request,
    staff: StaffUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(System).order_by(System.lab_id, System.system_number)
    lab_id = request.query_params.get("lab_id")
    if lab_id:
        stmt = stmt.where(System.lab_id == int(lab_id))
    rows = db.scalars(stmt).all()
    return {"items": [_system_dict(s) for s in rows]}


@router.post("/api/admin/systems")
def create_system(
    payload: SystemIn,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    system, raw_code = systems_service.create_system(db, payload.lab_id, payload.system_number)
    audit_service.record(
        db,
        staff=staff,
        action="add_system",
        details={"system_id": system.id, "lab_id": system.lab_id},
        source_ip=client_ip(request),
    )
    db.commit()
    return {
        **_system_dict(system),
        "pc_code": raw_code,
        "startup_link": systems_service.startup_link(raw_code),
        "startup_script_windows": systems_service.startup_script("windows", raw_code),
        "startup_script_linux": systems_service.startup_script("linux", raw_code),
    }


@router.patch("/api/admin/systems/{system_id}")
def update_system(
    system_id: int,
    payload: SystemUpdate,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    system = db.get(System, system_id)
    if system is None:
        raise ApiError(404, "unknown_system", "System not found")
    if payload.system_number is not None:
        system.system_number = payload.system_number.strip().upper()
    if payload.active is not None:
        system.active = payload.active
    audit_service.record(
        db, staff=staff, action="edit_system", details={"system_id": system.id},
        source_ip=client_ip(request),
    )
    db.commit()
    return _system_dict(system)


@router.post("/api/admin/systems/{system_id}/rotate-code")
def rotate_code(
    system_id: int,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    system = db.get(System, system_id)
    if system is None:
        raise ApiError(404, "unknown_system", "System not found")
    raw_code = systems_service.rotate_code(db, system)
    audit_service.record(
        db, staff=staff, action="rotate_code", details={"system_id": system.id},
        source_ip=client_ip(request),
    )
    db.commit()
    return {
        **_system_dict(system),
        "pc_code": raw_code,
        "startup_link": systems_service.startup_link(raw_code),
        "startup_script_windows": systems_service.startup_script("windows", raw_code),
        "startup_script_linux": systems_service.startup_script("linux", raw_code),
    }


@router.get("/api/admin/systems/{system_id}/startup-script")
def startup_script(
    system_id: int,
    request: Request,
    staff: StaffUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    """Download the startup script.

    The raw PC code is never stored, so the caller must supply it (from the
    one-time creation/rotation response) as ?code=; it is verified against the
    stored SHA-256 before the script is rendered.
    """
    system = db.get(System, system_id)
    if system is None:
        raise ApiError(404, "unknown_system", "System not found")
    code = request.query_params.get("code")
    if not code or hash_token(code) != system.token_hash:
        raise ApiError(403, "invalid_pc_code", "A valid one-time PC code is required")
    os_name = request.query_params.get("os", "windows")
    script = systems_service.startup_script(os_name, code)
    ext = "desktop" if os_name == "linux" else "bat"
    filename = f"{system.system_number}-startup.{ext}"
    return PlainTextResponse(
        script,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --------------------------------------------------------------------------- #
# Staff accounts
# --------------------------------------------------------------------------- #
def _require_admin(staff: StaffUser) -> None:
    if staff.role != "it_admin":
        raise ApiError(403, "forbidden", "IT admin only")


@router.get("/api/admin/staff")
def list_staff(
    staff: StaffUser = Depends(admin_only), db: Session = Depends(get_db)
) -> dict:
    rows = db.scalars(select(StaffUser).order_by(StaffUser.username)).all()
    return {"items": [_staff_dict(db, s) for s in rows]}


@router.post("/api/admin/staff")
def create_staff(
    payload: StaffIn,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    if db.scalar(select(StaffUser).where(StaffUser.username == payload.username)) is not None:
        raise ApiError(409, "duplicate_staff", "That username already exists")
    dept = _department_by_code(db, payload.department_code)
    if payload.role == "hod" and dept is None:
        raise ApiError(422, "department_required", "An HOD needs a department")
    new = StaffUser(
        username=payload.username.strip(),
        name=payload.name.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        department_id=dept.id if dept else None,
        active=True,
    )
    db.add(new)
    db.flush()
    for lab_id in payload.lab_ids:
        db.add(StaffLab(staff_id=new.id, lab_id=lab_id))
    audit_service.record(
        db, staff=staff, action="add_staff",
        details={"staff_id": new.id, "role": new.role}, source_ip=client_ip(request),
    )
    db.commit()
    return _staff_dict(db, new)


@router.patch("/api/admin/staff/{staff_id}")
def update_staff(
    staff_id: int,
    payload: StaffUpdate,
    request: Request,
    staff: StaffUser = Depends(csrf_guard),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(staff)
    target = db.get(StaffUser, staff_id)
    if target is None:
        raise ApiError(404, "unknown_staff", "Staff member not found")
    if payload.name is not None:
        target.name = payload.name.strip()
    if payload.password:
        target.password_hash = hash_password(payload.password)
    if payload.role is not None:
        target.role = payload.role
    if payload.department_code is not None:
        dept = _department_by_code(db, payload.department_code)
        target.department_id = dept.id if dept else None
    if payload.active is not None:
        target.active = payload.active
    if payload.lab_ids is not None:
        db.query(StaffLab).filter(StaffLab.staff_id == target.id).delete()
        for lab_id in payload.lab_ids:
            db.add(StaffLab(staff_id=target.id, lab_id=lab_id))
    audit_service.record(
        db, staff=staff, action="edit_staff", details={"staff_id": target.id},
        source_ip=client_ip(request),
    )
    db.commit()
    return _staff_dict(db, target)


# --------------------------------------------------------------------------- #
# Audit log
# --------------------------------------------------------------------------- #
@router.get("/api/admin/audit-log")
def audit_log(
    request: Request,
    staff: StaffUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> dict:
    q = request.query_params
    page, size = _page_args(request)
    stmt = select(AuditLog)
    if q.get("staff_id"):
        stmt = stmt.where(AuditLog.staff_id == int(q["staff_id"]))
    if q.get("entry_id"):
        stmt = stmt.where(AuditLog.entry_id == int(q["entry_id"]))
    if q.get("date_from"):
        start = dt.datetime.combine(dt.date.fromisoformat(q["date_from"]), dt.time.min)
        stmt = stmt.where(AuditLog.created_at >= start)
    if q.get("date_to"):
        end = dt.datetime.combine(dt.date.fromisoformat(q["date_to"]), dt.time.max)
        stmt = stmt.where(AuditLog.created_at <= end)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "staff_id": a.staff_id,
                "entry_id": a.entry_id,
                "action": a.action,
                "reason": a.reason,
                "details": a.details,
                "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ],
        "total": total,
        "page": page,
        "page_size": size,
    }


@router.get("/api/admin/departments")
def list_departments(
    staff: StaffUser = Depends(admin_only), db: Session = Depends(get_db)
) -> dict:
    rows = db.scalars(select(Department).order_by(Department.code)).all()
    return {"items": [{"id": d.id, "code": d.code, "name": d.name} for d in rows]}
