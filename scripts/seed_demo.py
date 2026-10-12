"""Seed demo data: departments, labs, systems (with startup links), students, entries.

Usage:
    python scripts/seed_demo.py [--wipe] [--students 200]

The PC codes are printed once. They exist only here and as a SHA-256 hash in the
database. Update demo staff passwords before any real use.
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
from app.deps import hash_token  # noqa: E402
from app.models import (  # noqa: E402
    AuditLog,
    Department,
    Entry,
    Lab,
    StaffLab,
    StaffUser,
    Student,
    System,
)
from app.security import hash_password  # noqa: E402
from app.services.systems import new_token, startup_link, startup_script  # noqa: E402
from app.timeutil import tz  # noqa: E402

DEPARTMENTS = [
    ("CSE", "Computer Science and Engineering"),
    ("ECE", "Electronics and Communication Engineering"),
    ("MEC", "Mechanical Engineering"),
]

LABS = [
    ("cse-lab-1", "CSE Lab 1", "CSE", dt.time(9, 0), dt.time(17, 0)),
    ("ece-lab-1", "ECE Lab 1", "ECE", dt.time(9, 0), dt.time(16, 0)),
]

STAFF = [
    ("itadmin", "IT Administrator", "it_admin", None, []),
    ("csehod", "CSE HOD", "hod", "CSE", []),
    ("incharge1", "CSE Lab In-charge", "lab_incharge", None, ["cse-lab-1"]),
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
    parser.add_argument("--with-entries", type=int, default=6)
    args = parser.parse_args()

    random.seed(42)

    with SessionLocal() as db:
        if args.wipe:
            wipe(db)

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

        # Systems + startup scripts.
        print("=" * 70)
        print("PC codes and startup links (shown once, not stored in plain text)")
        print("=" * 70)
        system_ids: list[int] = []
        for _lab_code, lab in labs.items():
            for index in range(1, 6):
                number = f"PC-{index:02d}"
                exists = db.scalar(
                    select(System).where(System.lab_id == lab.id, System.system_number == number)
                )
                if exists is None:
                    raw = new_token()
                    system = System(
                        lab_id=lab.id, system_number=number, token_hash=hash_token(raw)
                    )
                    db.add(system)
                    db.flush()
                    print(f"{lab.code} {number}: {startup_link(raw)}")
                    print(f"  Windows .bat   -> {startup_script('windows', raw).strip()}")
                    print(f"  Linux .desktop -> {startup_script('linux', raw).splitlines()[3].strip()}")
                else:
                    system_ids.append(exists.id)
                    continue
                system_ids.append(system.id)
        print("=" * 70)

        # Students.
        existing_students = db.scalar(select(Student).limit(1)) is not None
        if not existing_students:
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

        # A few entries for today.
        if args.with_entries:
            students = list(db.scalars(select(Student).limit(args.with_entries)).all())
            lab = labs["cse-lab-1"]
            today = dt.datetime.now(tz()).date().isoformat()
            for index, student in enumerate(students):
                start_hour = 9 + index
                if start_hour >= 17:
                    break
                starts_at = dt.datetime.fromisoformat(f"{today}T{start_hour:02d}:00:00").replace(
                    tzinfo=tz()
                )
                ends_at = starts_at + dt.timedelta(hours=1)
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
                        system_id=system_ids[index % len(system_ids)] if system_ids else None,
                        starts_at=starts_at,
                        ends_at=ends_at,
                    )
                )

        db.commit()

    print("Demo data ready. Demo staff logins use password 'password123':")
    for username, name, role, _, _ in STAFF:
        print(f"  {username:12s} {role:12s} {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
