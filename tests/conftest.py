"""Pytest fixtures for PRD_Idea1.md v1.3. Uses a real PostgreSQL 16 database (labregister_test).

The test database is recreated and migrated to head once per session. Each test
starts from empty operational tables while keeping the seeded `time_slots` rows.
"""

from __future__ import annotations

import datetime as dt
import os

# --- environment must be set before importing the app ---------------------- #
TEST_DB_NAME = "labregister_test"
os.environ["DATABASE_URL"] = (
    f"postgresql+psycopg://labregister:labregister@127.0.0.1:5432/{TEST_DB_NAME}"
)
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["ALLOWED_NETS"] = "127.0.0.1/32,::1/128"
os.environ["TRUSTED_PROXIES"] = "127.0.0.1,::1"
os.environ["COOKIE_SECURE"] = "false"
os.environ["LAB_DOMAIN"] = "test.local"
os.environ["AUTOFILL_RATE"] = "1000"
os.environ["PC_LOOKUP_RATE"] = "1000"
os.environ["SUBMIT_RATE"] = "1000"
os.environ["TIMEZONE"] = "Asia/Kolkata"
os.environ["MORNING_CUTOFF"] = "12:35"
os.environ["AFTERNOON_START"] = "13:30"
os.environ["ENTRY_CLOSES_AT"] = "16:00"

import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Department,
    Lab,
    StaffLab,
    StaffUser,
    Student,
    System,
    TimeSlot,
)
from app.security import hash_password, rate_limiter  # noqa: E402
from app.timeutil import tz  # noqa: E402

ALLOWED_CLIENT = ("127.0.0.1", 51000)
BLOCKED_CLIENT = ("8.8.8.8", 51000)


def _reset_schema() -> None:
    """Reset the test database schema without requiring CREATEDB privilege."""
    with psycopg.connect(
        f"postgresql://labregister:labregister@127.0.0.1:5432/{TEST_DB_NAME}",
        autocommit=True,
    ) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")


@pytest.fixture(scope="session", autouse=True)
def _database() -> None:
    _reset_schema()
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def _clean() -> None:
    rate_limiter.reset()
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE entries, audit_log, student_imports, staff_labs, "
                "systems, staff_users, students, labs, departments RESTART IDENTITY CASCADE"
            )
        )
    yield


class ClientAddress:
    """ASGI wrapper that fixes the client address the app sees."""

    def __init__(self, asgi_app, ip: str) -> None:
        self.app = asgi_app
        self.ip = ip

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") == "http":
            scope = dict(scope)
            scope["client"] = (self.ip, 51000)
        await self.app(scope, receive, send)


def _client(peer: tuple[str, int]) -> TestClient:
    return TestClient(ClientAddress(app, peer[0]))


def new_client(peer: tuple[str, int] = ALLOWED_CLIENT) -> TestClient:
    return _client(peer)


@pytest.fixture
def client() -> TestClient:
    return _client(ALLOWED_CLIENT)


@pytest.fixture
def blocked_client() -> TestClient:
    return _client(BLOCKED_CLIENT)


class Seed:
    def __init__(self, **data) -> None:
        self.__dict__.update(data)


@pytest.fixture
def seed(_clean) -> Seed:
    with SessionLocal() as db:
        cse = Department(code="CSE", name="Computer Science")
        ece = Department(code="ECE", name="Electronics")
        db.add_all([cse, ece])
        db.flush()

        cse_lab = Lab(
            code="cse-lab-1",
            name="CSE Lab 1",
            department_id=cse.id,
            opens_at=dt.time(9, 0),
            closes_at=dt.time(16, 0),
        )
        ece_lab = Lab(
            code="ece-lab-1",
            name="ECE Lab 1",
            department_id=ece.id,
            opens_at=dt.time(9, 0),
            closes_at=dt.time(16, 0),
        )
        db.add_all([cse_lab, ece_lab])
        db.flush()

        sys_1851 = System(lab_id=cse_lab.id, system_number="1851", active=True)
        sys_1852 = System(lab_id=cse_lab.id, system_number="1852", active=True)
        sys_inactive = System(lab_id=cse_lab.id, system_number="1899", active=False)
        sys_ece = System(lab_id=ece_lab.id, system_number="1901", active=True)
        db.add_all([sys_1851, sys_1852, sys_inactive, sys_ece])
        db.flush()

        student = Student(
            register_number="22CSE001", name="Asha Rao", department_id=cse.id, year=2
        )
        other = Student(
            register_number="22CSE002", name="Bala Kumar", department_id=cse.id, year=3
        )
        ece_student = Student(
            register_number="22ECE001", name="Chitra N", department_id=ece.id, year=1
        )
        inactive_student = Student(
            register_number="22CSE999",
            name="Left College",
            department_id=cse.id,
            year=2,
            active=False,
        )
        db.add_all([student, other, ece_student, inactive_student])
        db.flush()

        staff_pw = hash_password("password123")
        itadmin = StaffUser(
            username="itadmin", name="IT Admin", password_hash=staff_pw, role="it_admin"
        )
        hod = StaffUser(
            username="csehod",
            name="CSE HOD",
            password_hash=staff_pw,
            role="hod",
            department_id=cse.id,
        )
        incharge = StaffUser(
            username="incharge1", name="CSE Incharge", password_hash=staff_pw, role="lab_incharge"
        )
        ece_incharge = StaffUser(
            username="eceincharge", name="ECE Incharge", password_hash=staff_pw, role="lab_incharge"
        )
        db.add_all([itadmin, hod, incharge, ece_incharge])
        db.flush()
        db.add_all(
            [
                StaffLab(staff_id=incharge.id, lab_id=cse_lab.id),
                StaffLab(staff_id=ece_incharge.id, lab_id=ece_lab.id),
            ]
        )

        slot_map = {s.code: s.id for s in db.scalars(select(TimeSlot)).all()}
        db.commit()

        data = {
            "cse": cse.id,
            "ece": ece.id,
            "cse_lab": cse_lab.id,
            "ece_lab": ece_lab.id,
            "cse_lab_code": cse_lab.code,
            "ece_lab_code": ece_lab.code,
            "system": sys_1851.id,
            "system_2": sys_1852.id,
            "system_num": sys_1851.system_number,
            "system_2_num": sys_1852.system_number,
            "inactive_system": sys_inactive.id,
            "inactive_system_num": sys_inactive.system_number,
            "ece_system": sys_ece.id,
            "ece_system_num": sys_ece.system_number,
            "student": student.register_number,
            "other": other.register_number,
            "ece_student": ece_student.register_number,
            "inactive_student": inactive_student.register_number,
            "itadmin": itadmin.id,
            "hod": hod.id,
            "incharge": incharge.id,
            "ece_incharge": ece_incharge.id,
            "slot_1_id": slot_map["slot_1"],
            "slot_2_id": slot_map["slot_2"],
            "slot_3_id": slot_map["slot_3"],
        }
    return Seed(**data)


def login(client, username: str, password: str = "password123") -> str:
    """Log in and return the CSRF token."""
    res = client.post(
        "/staff/login",
        json={"username": username, "password": password},
        headers={"Accept": "application/json"},
    )
    assert res.status_code == 200, res.text
    return client.cookies.get("lr_csrf")


def csrf_headers(client) -> dict:
    return {"X-CSRF-Token": client.cookies.get("lr_csrf") or ""}


def open_moment() -> dt.datetime:
    """Return a deterministic timestamp on today's date inside morning lab hours (10:00)."""
    d = dt.datetime.now(tz()).date()
    return dt.datetime.combine(d, dt.time(10, 0)).replace(tzinfo=tz())


def make_entry(
    client,
    *,
    register_number: str,
    system_number: str = "1851",
    slots: list[str] | None = None,
):
    body = {
        "register_number": register_number,
        "system_number": system_number,
        "slots": slots if slots is not None else ["slot_1"],
    }
    return client.post("/api/entries", json=body)


def today() -> str:
    return dt.datetime.now(tz()).date().isoformat()


__all__ = [
    "ALLOWED_CLIENT",
    "BLOCKED_CLIENT",
    "csrf_headers",
    "login",
    "make_entry",
    "new_client",
    "open_moment",
    "today",
]
