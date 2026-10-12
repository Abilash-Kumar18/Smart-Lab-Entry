"""Pytest fixtures. Uses a real PostgreSQL 16 database (labregister_test).

The test database is created and migrated once per session. Each test starts
from an empty schema so the exclusion constraint and GiST indexes are present.
"""

from __future__ import annotations

import datetime as dt
import os

# --- environment must be set before importing the app ---------------------- #
TEST_DB_NAME = "labregister_test"
ADMIN_URL = "postgresql://labregister:labregister@127.0.0.1:5432/postgres"
os.environ["DATABASE_URL"] = (
    f"postgresql+psycopg://labregister:labregister@127.0.0.1:5432/{TEST_DB_NAME}"
)
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["ALLOWED_NETS"] = "127.0.0.1/32,::1/128"
os.environ["TRUSTED_PROXIES"] = "127.0.0.1,::1"
os.environ["COOKIE_SECURE"] = "false"
os.environ["LAB_DOMAIN"] = "test.local"
os.environ["AUTOFILL_RATE"] = "1000"
os.environ["SUBMIT_RATE"] = "1000"
os.environ["TIMEZONE"] = "Asia/Kolkata"

import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.deps import hash_token  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Department, Lab, StaffLab, StaffUser, Student, System  # noqa: E402
from app.security import hash_password, rate_limiter  # noqa: E402
from app.timeutil import tz  # noqa: E402

ALLOWED_CLIENT = ("127.0.0.1", 51000)
BLOCKED_CLIENT = ("8.8.8.8", 51000)


def _recreate_database() -> None:
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB_NAME}")


@pytest.fixture(scope="session", autouse=True)
def _database() -> None:
    _recreate_database()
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
    """ASGI wrapper that fixes the client address the app sees.

    Starlette's TestClient (0.41) has no `client=` argument, so the socket peer
    is set here to test the allow-list middleware.
    """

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
            closes_at=dt.time(17, 0),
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

        raw_pc = "PC-CODE-CSE-01"
        system = System(
            lab_id=cse_lab.id, system_number="PC-01", token_hash=hash_token(raw_pc), active=True
        )
        inactive_system = System(
            lab_id=cse_lab.id,
            system_number="PC-02",
            token_hash=hash_token("PC-CODE-INACTIVE"),
            active=False,
        )
        ece_system = System(
            lab_id=ece_lab.id, system_number="PC-01", token_hash=hash_token("PC-CODE-ECE-01")
        )
        db.add_all([system, inactive_system, ece_system])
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
            register_number="22CSE999", name="Left College", department_id=cse.id, year=2,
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
        db.commit()

        data = {
            "cse": cse.id,
            "ece": ece.id,
            "cse_lab": cse_lab.id,
            "ece_lab": ece_lab.id,
            "cse_lab_code": cse_lab.code,
            "ece_lab_code": ece_lab.code,
            "system": system.id,
            "system_pc_hash": hash_token(raw_pc),
            "raw_pc": raw_pc,
            "inactive_system": inactive_system.id,
            "inactive_pc_hash": hash_token("PC-CODE-INACTIVE"),
            "ece_system": ece_system.id,
            "ece_pc_hash": hash_token("PC-CODE-ECE-01"),
            "student": student.register_number,
            "other": other.register_number,
            "ece_student": ece_student.register_number,
            "inactive_student": inactive_student.register_number,
            "itadmin": itadmin.id,
            "hod": hod.id,
            "incharge": incharge.id,
            "ece_incharge": ece_incharge.id,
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


def make_entry(client, *, register_number: str, in_time: str = "10:00", out_time: str = "11:00", lab_code: str | None = None):
    body = {"register_number": register_number, "in_time": in_time, "out_time": out_time}
    if lab_code:
        body["lab_code"] = lab_code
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
    "today",
]
