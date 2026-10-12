"""Student lookup (autofill) and CSV import."""

from __future__ import annotations

import csv
import datetime as dt
import io

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import Department, StaffUser, Student, StudentImport


def lookup(db: Session, register_number: str) -> dict:
    """Return only name, department and year (privacy: no listings, no search)."""
    register = register_number.strip().upper().replace(" ", "")
    if not register:
        raise ApiError(404, "unknown_student", "Unknown register number")
    student = db.get(Student, register)
    if student is None or not student.active:
        raise ApiError(404, "unknown_student", "That register number is not on the student list")
    department = db.get(Department, student.department_id)
    return {
        "register_number": student.register_number,
        "name": student.name,
        "department": department.name if department else "",
        "year": student.year,
    }


def _department_map(db: Session) -> dict[str, Department]:
    return {d.code.upper(): d for d in db.scalars(select(Department)).all()}


def import_csv(
    db: Session, staff: StaffUser, filename: str, content: bytes
) -> dict:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ApiError(422, "bad_csv", "File must be UTF-8 encoded CSV") from exc

    reader = csv.DictReader(io.StringIO(text))
    required = {"register_number", "name", "department_code", "year"}
    if reader.fieldnames is None or not required.issubset({f.strip() for f in reader.fieldnames}):
        raise ApiError(422, "bad_csv", f"CSV must have columns: {', '.join(sorted(required))}")

    departments = _department_map(db)
    added = updated = rejected = 0
    rejected_rows: list[dict] = []

    for line_no, raw in enumerate(reader, start=2):
        row = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        register = row.get("register_number", "").upper().replace(" ", "")
        if not register or not row.get("name"):
            rejected += 1
            rejected_rows.append({"line": line_no, "reason": "missing register number or name"})
            continue
        dept = departments.get(row.get("department_code", "").upper())
        if dept is None:
            rejected += 1
            rejected_rows.append(
                {"line": line_no, "reason": f"unknown department code '{row.get('department_code')}'"}
            )
            continue
        try:
            year = int(row.get("year", ""))
        except ValueError:
            rejected += 1
            rejected_rows.append({"line": line_no, "reason": "year must be a number"})
            continue
        if not 1 <= year <= 6:
            rejected += 1
            rejected_rows.append({"line": line_no, "reason": "year must be between 1 and 6"})
            continue

        student = db.get(Student, register)
        if student is None:
            student = Student(
                register_number=register,
                name=row["name"],
                department_id=dept.id,
                year=year,
                active=True,
            )
            db.add(student)
            # Flush so a later row with the same register number finds this
            # student in the identity map and updates it instead of inserting
            # a duplicate (which would raise a PK violation on commit).
            db.flush()
            added += 1
        else:
            student.name = row["name"]
            student.department_id = dept.id
            student.year = year
            student.active = True
            student.updated_at = dt.datetime.now(dt.UTC)
            updated += 1

    db.add(
        StudentImport(
            staff_id=staff.id,
            filename=filename,
            rows_added=added,
            rows_updated=updated,
            rows_rejected=rejected,
        )
    )
    db.flush()
    return {
        "rows_added": added,
        "rows_updated": updated,
        "rows_rejected": rejected,
        "rejected_rows": rejected_rows[:100],
    }
