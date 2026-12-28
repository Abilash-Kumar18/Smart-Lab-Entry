"""Seed demo data for PRD_Idea1.md v1.3.

Usage:
    python scripts/seed_demo.py [--wipe] [--students 200]

Seeds departments, labs (09:00-16:00), time_slots, globally unique numeric PC
numbers (1851-1855, 1901-1905), students, demo staff accounts, and sample entries.
Update demo staff passwords before any real use.
"""

from __future__ import annotations

import argparse
import datetime as dt
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    AuditLog,
    Department,
    Entry,
    Lab,
    StaffLab,
    StaffUser,
    Student,
    System,
    TimeSlot,
)
from app.security import hash_password  # noqa: E402
from app.timeutil import combine, tz  # noqa: E402

DEPARTMENTS = [
    ("CSE", "Computer Science and Engineering"),
    ("ECE", "Electronics and Communication Engineering"),
    ("MEC", "Mechanical Engineering"),
]

LABS = [
    ("cse-lab-1", "CSE Lab 1", "CSE", dt.time(9, 0), dt.time(16, 0)),
    ("ece-lab-1", "ECE Lab 1", "ECE", dt.time(9, 0), dt.time(16, 0)),
]

SYSTEM_NUMBERS = {
    "cse-lab-1": ["1851", "1852", "1853", "1854", "1855"],
    "ece-lab-1": ["1901", "1902", "1903", "1904", "1905"],
}

TIME_SLOTS = [
    ("slot_1", "Slot 1 (09:00 - 10:40)", dt.time(9, 0), dt.time(10, 40), 1),
    ("slot_2", "Slot 2 (10:55 - 12:30)", dt.time(10, 55), dt.time(12, 30), 2),
    ("slot_3", "Slot 3 (13:30 - 16:00)", dt.time(13, 30), dt.time(16, 0), 3),
]

STAFF = [
    ("itadmin", "IT Administrator", "it_admin", None, []),
    ("csehod", "CSE HOD", "hod", "CSE", []),
    ("incharge1", "CSE Lab In-charge", "lab_incharge", None, ["cse-lab-1"]),
    ("eceincharge", "ECE Lab In-charge", "lab_incharge", None, ["ece-lab-1"]),
]


def wipe(db) -> None:
    db.execute(delete(AuditLog))
    db.execute(delete(Entry))
    db.execute(delete(StaffLab))
    db.execute(delete(StaffUser))
    db.execute(delete(System))
    db.execute(delete(Student))
    db.execute(delete(Lab))
    db.execute(delete(Department))
    db.flush()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wipe", action="store_true", help="Delete all data first")
    parser.add_argument("--students", type=int, default=200)
    parser.add_argument("--with-entries", type=int, default=5)
    args = parser.parse_args()

    random.seed(42)

    with SessionLocal() as db:
        if args.wipe:
            wipe(db)

        # Ensure seeded time_slots exist.
        slots: dict[str, TimeSlot] = {}
        for code, label, starts, ends, order in TIME_SLOTS:
            slot = db.scalar(select(TimeSlot).where(TimeSlot.code == code))
            if slot is None:
                slot = TimeSlot(
                    code=code,
                    label=label,
                    starts_at=starts,
                    ends_at=ends,
                    sort_order=order,
                    active=True,
                )
                db.add(slot)
                db.flush()
            slots[code] = slot

        departments: dict[str, Department] = {}
        for code, name in DEPARTMENTS:
            dept = db.scalar(select(Department).where(Department.code == code))
            if dept is None:
                dept = Department(code=code, name=name)
                db.add(dept)
                db.flush()
            departments[code] = dept

        labs: dict[str, Lab] = {}
        for code, name, dept_code, opens, closes in LABS:
            lab = db.scalar(select(Lab).where(Lab.code == code))
            if lab is None:
                lab = Lab(
                    code=code,
                    name=name,
                    department_id=departments[dept_code].id,
                    opens_at=opens,
                    closes_at=closes,
                )
                db.add(lab)
                db.flush()
            labs[code] = lab

        # Staff.
        for username, name, role, dept_code, lab_codes in STAFF:
            if db.scalar(select(StaffUser).where(StaffUser.username == username)) is None:
                staff = StaffUser(
                    username=username,
                    name=name,
                    password_hash=hash_password("password123"),
                    role=role,
                    department_id=departments[dept_code].id if dept_code else None,
                )
                db.add(staff)
                db.flush()
                for lab_code in lab_codes:
                    db.add(StaffLab(staff_id=staff.id, lab_id=labs[lab_code].id))

        # Globally unique numeric PC systems.
        cse_systems: list[System] = []
        for lab_code, numbers in SYSTEM_NUMBERS.items():
            lab = labs[lab_code]
            for number in numbers:
                existing = db.scalar(select(System).where(System.system_number == number))
                if existing is None:
                    existing = System(lab_id=lab.id, system_number=number, active=True)
                    db.add(existing)
                    db.flush()
                if lab_code == "cse-lab-1":
                    cse_systems.append(existing)

        # Students.
        if db.scalar(select(Student).limit(1)) is None:
            dept_codes = list(departments.keys())
            for i in range(1, args.students + 1):
                dept = departments[dept_codes[i % len(dept_codes)]]
                register = f"{20 + (i % 4)}{dept.code}{i:03d}"
                year = (i % 4) + 1
                db.add(
                    Student(
                        register_number=register,
                        name=f"Student {i:03d}",
                        department_id=dept.id,
                        year=year,
                    )
                )
            db.flush()

        # Sample entries for today.
        if args.with_entries and cse_systems:
            students = list(db.scalars(select(Student).limit(args.with_entries)).all())
            lab = labs["cse-lab-1"]
            slot = slots["slot_1"]
            today_date = dt.datetime.now(tz()).date()
            starts_at = combine(today_date, slot.starts_at)
            ends_at = combine(today_date, slot.ends_at)
            for idx, student in enumerate(students):
                already = db.scalar(
                    select(Entry).where(
                        Entry.register_number == student.register_number,
                        Entry.starts_at == starts_at,
                    )
                )
                if already:
                    continue
                db.add(
                    Entry(
                        register_number=student.register_number,
                        student_name=student.name,
                        department_id=student.department_id,
                        student_year=student.year,
                        lab_id=lab.id,
                        system_id=cse_systems[idx % len(cse_systems)].id,
                        slot_id=slot.id,
                        starts_at=starts_at,
                        ends_at=ends_at,
                    )
                )

        db.commit()

    print("Demo data ready (PC numbers: 1851-1855 in CSE Lab 1, 1901-1905 in ECE Lab 1).")
    print("Demo staff logins use password 'password123':")
    for username, name, role, _, _ in STAFF:
        print(f"  {username:12s} {role:12s} {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
