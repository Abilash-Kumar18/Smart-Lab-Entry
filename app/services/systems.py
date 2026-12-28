"""System (PC) lookup, CRUD, and CSV import (globally unique numeric PC numbers)."""

from __future__ import annotations

import csv
import io
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.errors import ApiError
from app.models import Lab, System

_PC_RE = re.compile(settings.pc_number_pattern)
_TRUE_VALUES = {"1", "true", "yes", "y", "active"}
_FALSE_VALUES = {"0", "false", "no", "n", "inactive"}


def _clean_number(raw: str) -> str:
    cleaned = (raw or "").strip()
    if not _PC_RE.match(cleaned):
        raise ApiError(422, "bad_system_number", "PC number must be digits only (e.g. 1852)")
    return cleaned


def lookup_active(db: Session, system_number: str) -> System:
    number = _clean_number(system_number)
    system = db.scalar(
        select(System)
        .options(joinedload(System.lab))
        .where(System.system_number == number, System.active.is_(True))
    )
    if system is None:
        raise ApiError(
            422,
            "unknown_system",
            f"PC number '{number}' is not registered or is inactive",
        )
    if system.lab is None or not system.lab.active:
        raise ApiError(422, "lab_inactive", "The lab assigned to this PC is currently inactive")
    return system


def public_info(db: Session, system_number: str) -> dict:
    """Return minimal PC info for the student form (number + lab name only)."""
    system = lookup_active(db, system_number)
    return {
        "system_number": system.system_number,
        "lab_name": system.lab.name,
    }


def create_system(
    db: Session, lab_id: int, system_number: str, *, active: bool = True
) -> System:
    lab = db.get(Lab, lab_id)
    if lab is None:
        raise ApiError(404, "unknown_lab", "Lab not found")
    number = _clean_number(system_number)
    if db.scalar(select(System).where(System.system_number == number)) is not None:
        raise ApiError(409, "duplicate_system", f"PC number '{number}' already exists")
    system = System(lab_id=lab_id, system_number=number, active=active)
    db.add(system)
    db.flush()
    db.refresh(system)
    return system


def _parse_active(raw: str | None) -> bool | None:
    if raw is None or not raw.strip():
        return True
    val = raw.strip().lower()
    if val in _TRUE_VALUES:
        return True
    if val in _FALSE_VALUES:
        return False
    return None


def import_csv(db: Session, content: bytes) -> dict:
    """Import or update PC systems from CSV (system_number, lab_code[, active])."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ApiError(422, "bad_csv", "File must be UTF-8 encoded CSV") from exc

    reader = csv.DictReader(io.StringIO(text))
    required = {"system_number", "lab_code"}
    headers = {f.strip() for f in (reader.fieldnames or []) if f}
    if not required.issubset(headers):
        raise ApiError(
            422,
            "bad_csv",
            f"CSV must have columns: {', '.join(sorted(required))}",
        )

    labs = {
        lab.code.lower(): lab for lab in db.scalars(select(Lab)).all()
    }
    added = updated = rejected = 0
    rejected_rows: list[dict] = []

    for line_no, raw in enumerate(reader, start=2):
        row = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        number = row.get("system_number", "")
        if not number or not _PC_RE.match(number):
            rejected += 1
            rejected_rows.append(
                {"line": line_no, "reason": f"invalid PC number '{number}'"}
            )
            continue

        lab_code = row.get("lab_code", "").lower()
        lab = labs.get(lab_code)
        if lab is None:
            rejected += 1
            rejected_rows.append(
                {"line": line_no, "reason": f"unknown lab code '{row.get('lab_code', '')}'"}
            )
            continue

        active = _parse_active(row.get("active"))
        if active is None:
            rejected += 1
            rejected_rows.append(
                {"line": line_no, "reason": f"invalid active value '{row.get('active', '')}'"}
            )
            continue

        existing = db.scalar(select(System).where(System.system_number == number))
        if existing is None:
            db.add(System(lab_id=lab.id, system_number=number, active=active))
            # Flush so a duplicate system_number later in the same CSV updates instead of crashing.
            db.flush()
            added += 1
        else:
            existing.lab_id = lab.id
            existing.active = active
            db.flush()
            updated += 1

    return {
        "rows_added": added,
        "rows_updated": updated,
        "rows_rejected": rejected,
        "rejected_rows": rejected_rows[:100],
    }


def list_with_labs(db: Session, *, lab_id: int | None = None, q: str | None = None) -> list[System]:
    stmt = select(System).options(joinedload(System.lab))
    if lab_id is not None:
        stmt = stmt.where(System.lab_id == lab_id)
    if q:
        needle = q.strip()
        stmt = stmt.where(func.upper(System.system_number).like(f"%{needle.upper()}%"))
    return list(db.scalars(stmt.order_by(System.system_number)).all())
