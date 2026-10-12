"""Audit-log helper."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditLog, StaffUser


def record(
    db: Session,
    *,
    staff: StaffUser | None,
    action: str,
    entry_id: int | None = None,
    reason: str | None = None,
    details: dict | None = None,
    source_ip: str | None = None,
) -> AuditLog:
    row = AuditLog(
        staff_id=staff.id if staff else None,
        entry_id=entry_id,
        action=action,
        reason=reason,
        details=details,
        source_ip=source_ip,
    )
    db.add(row)
    db.flush()
    return row
