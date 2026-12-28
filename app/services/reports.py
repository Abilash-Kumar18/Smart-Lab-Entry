"""Reports: summary (lab/dept/year/day/slot), live view, and PC conflicts."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Date, cast, func, select, text
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.errors import ApiError
from app.models import Department, Entry, Lab, TimeSlot
from app.timeutil import day_bounds, now


def _hours():
    return func.sum(func.extract("epoch", Entry.ends_at - Entry.starts_at)) / 3600.0


def summary(
    db: Session,
    *,
    dimension: str,
    date_from: dt.date | None,
    date_to: dt.date | None,
    lab_ids: list[int] | None,
) -> list[dict]:
    if dimension not in ("lab", "department", "year", "day", "slot"):
        raise ApiError(
            422,
            "bad_dimension",
            "dimension must be lab, department, year, day or slot",
        )

    stmt = select(func.count().label("count"), _hours().label("hours")).where(
        Entry.status == "active"
    )
    if dimension == "lab":
        stmt = (
            stmt.add_columns(Entry.lab_id.label("key"), Lab.name.label("label"))
            .join(Lab, Entry.lab_id == Lab.id)
            .group_by(Entry.lab_id, Lab.name)
            .order_by(Lab.name)
        )
    elif dimension == "department":
        stmt = (
            stmt.add_columns(Entry.department_id.label("key"), Department.name.label("label"))
            .join(Department, Entry.department_id == Department.id)
            .group_by(Entry.department_id, Department.name)
            .order_by(Department.name)
        )
    elif dimension == "year":
        stmt = (
            stmt.add_columns(Entry.student_year.label("key"), Entry.student_year.label("label"))
            .group_by(Entry.student_year)
            .order_by(Entry.student_year)
        )
    elif dimension == "slot":
        stmt = (
            stmt.add_columns(
                Entry.slot_id.label("key"),
                func.coalesce(TimeSlot.label, "Custom / edited").label("label"),
            )
            .outerjoin(TimeSlot, Entry.slot_id == TimeSlot.id)
            .group_by(Entry.slot_id, TimeSlot.label, TimeSlot.sort_order)
            .order_by(TimeSlot.sort_order.nulls_last(), Entry.slot_id)
        )
    else:
        day = cast(func.timezone(settings.timezone, Entry.starts_at), Date)
        stmt = (
            stmt.add_columns(day.label("key"), day.label("label"))
            .group_by(day)
            .order_by(day)
        )

    if lab_ids is not None:
        stmt = stmt.where(Entry.lab_id.in_(lab_ids)) if lab_ids else stmt.where(False)
    if date_from is not None:
        start, _ = day_bounds(date_from)
        stmt = stmt.where(Entry.starts_at >= start)
    if date_to is not None:
        _, end = day_bounds(date_to)
        stmt = stmt.where(Entry.starts_at < end)

    rows = db.execute(stmt).all()
    return [
        {
            "key": r.key.isoformat() if isinstance(r.key, dt.date) else r.key,
            "label": r.label.isoformat() if isinstance(r.label, dt.date) else str(r.label),
            "count": int(r.count),
            "hours": round(float(r.hours or 0), 2),
        }
        for r in rows
    ]


def live_now(db: Session, lab_ids: list[int] | None) -> list[Entry]:
    moment = now()
    stmt = (
        select(Entry)
        .options(
            joinedload(Entry.lab),
            joinedload(Entry.system),
            joinedload(Entry.slot),
        )
        .where(
            Entry.status == "active",
            Entry.starts_at <= moment,
            Entry.ends_at > moment,
        )
    )
    if lab_ids is not None:
        stmt = stmt.where(Entry.lab_id.in_(lab_ids)) if lab_ids else stmt.where(False)
    return list(db.scalars(stmt.order_by(Entry.lab_id, Entry.system_id)).all())


def conflicts(db: Session, lab_ids: list[int] | None) -> list[dict]:
    """Two different students on the same PC in overlapping active slots."""
    if lab_ids is not None and not lab_ids:
        return []
    lab_clause = ""
    params: dict = {}
    if lab_ids is not None:
        lab_clause = "AND a.lab_id = ANY(:lab_ids)"
        params["lab_ids"] = lab_ids
    sql = text(
        f"""
        SELECT a.id AS a_id, b.id AS b_id,
               a.system_id, s.system_number,
               a.lab_id, l.name AS lab_name,
               a.register_number AS a_reg, b.register_number AS b_reg,
               a.student_name AS a_name, b.student_name AS b_name,
               a.starts_at AS a_start, a.ends_at AS a_end,
               b.starts_at AS b_start, b.ends_at AS b_end
        FROM entries a
        JOIN entries b
          ON a.system_id = b.system_id
         AND a.id < b.id
         AND a.register_number <> b.register_number
         AND tstzrange(a.starts_at, a.ends_at) && tstzrange(b.starts_at, b.ends_at)
        JOIN systems s ON s.id = a.system_id
        JOIN labs l ON l.id = a.lab_id
        WHERE a.status = 'active' AND b.status = 'active'
          {lab_clause}
        ORDER BY a.starts_at DESC
        """
    )
    rows = db.execute(sql, params).mappings().all()
    return [dict(r) for r in rows]
