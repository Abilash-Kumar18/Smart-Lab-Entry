"""Milestone 5: admin area."""

from __future__ import annotations

import io

from app.db import SessionLocal
from app.models import Student, System
from tests.conftest import csrf_headers, login


def test_admin_routes_require_it_admin(client, seed):
    login(client, "incharge1")
    assert client.get("/api/admin/labs").status_code == 403
    assert client.get("/api/admin/staff").status_code == 403


def test_add_and_list_labs(client, seed):
    login(client, "itadmin")
    res = client.post(
        "/api/admin/labs",
        json={
            "code": "mech-lab-1",
            "name": "Mech Lab",
            "department_code": "CSE",
            "opens_at": "09:00",
            "closes_at": "18:00",
        },
        headers=csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    data = client.get("/api/admin/labs").json()
    assert any(lab["code"] == "mech-lab-1" for lab in data["items"])


def test_add_lab_bad_hours(client, seed):
    login(client, "itadmin")
    res = client.post(
        "/api/admin/labs",
        json={"code": "x", "name": "X", "opens_at": "18:00", "closes_at": "09:00"},
        headers=csrf_headers(client),
    )
    assert res.status_code == 422


def test_create_system_returns_code_once_and_stores_hash(client, seed):
    login(client, "itadmin")
    res = client.post(
        "/api/admin/systems",
        json={"lab_id": seed.cse_lab, "system_number": "PC-99"},
        headers=csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    raw = body["pc_code"]
    assert raw
    assert "s=" + raw in body["startup_link"]
    assert "start" in body["startup_script_windows"]

    with SessionLocal() as db:
        system = db.query(System).filter(System.system_number == "PC-99").one()
        assert system.token_hash != raw
        assert len(system.token_hash) == 64


def test_rotate_code_changes_hash(client, seed):
    login(client, "itadmin")
    with SessionLocal() as db:
        before = db.get(System, seed.system).token_hash
    res = client.post(
        f"/api/admin/systems/{seed.system}/rotate-code", headers=csrf_headers(client)
    )
    assert res.status_code == 200
    with SessionLocal() as db:
        after = db.get(System, seed.system).token_hash
    assert before != after
    assert after != res.json()["pc_code"]


def test_startup_script_requires_valid_code(client, seed):
    login(client, "itadmin")
    assert (
        client.get(f"/api/admin/systems/{seed.system}/startup-script?os=windows").status_code == 403
    )
    res = client.get(
        f"/api/admin/systems/{seed.system}/startup-script"
        f"?os=linux&code={seed.raw_pc}"
    )
    assert res.status_code == 200
    assert "xdg-open" in res.text


def test_import_students_csv(client, seed):
    login(client, "itadmin")
    csv_content = (
        "register_number,name,department_code,year\n"
        "23CSE100,New Student,CSE,1\n"
        "23ECE100,Other Student,ECE,2\n"
        "23XXX100,Bad Dept,NOPE,1\n"
        "23CSE100,Duplicate Update,CSE,4\n"
    )
    files = {"file": ("students.csv", io.BytesIO(csv_content.encode()), "text/csv")}
    res = client.post("/api/admin/students/import", files=files, headers=csrf_headers(client))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["rows_added"] == 2
    assert body["rows_updated"] == 1
    assert body["rows_rejected"] == 1

    with SessionLocal() as db:
        assert db.get(Student, "23CSE100").year == 4


def test_add_student_and_duplicate(client, seed):
    login(client, "itadmin")
    payload = {
        "register_number": "24CSE001",
        "name": "Fresh",
        "department_code": "CSE",
        "year": 1,
    }
    assert (
        client.post("/api/admin/students", json=payload, headers=csrf_headers(client)).status_code
        == 200
    )
    assert (
        client.post("/api/admin/students", json=payload, headers=csrf_headers(client)).status_code
        == 409
    )


def test_add_staff_and_list(client, seed):
    login(client, "itadmin")
    res = client.post(
        "/api/admin/staff",
        json={
            "username": "newincharge",
            "name": "New Incharge",
            "password": "password123",
            "role": "lab_incharge",
            "lab_ids": [seed.cse_lab],
        },
        headers=csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    data = client.get("/api/admin/staff").json()
    assert any(s["username"] == "newincharge" for s in data["items"])


def test_hod_requires_department(client, seed):
    login(client, "itadmin")
    res = client.post(
        "/api/admin/staff",
        json={
            "username": "hodx",
            "name": "HOD X",
            "password": "password123",
            "role": "hod",
        },
        headers=csrf_headers(client),
    )
    assert res.status_code == 422


def test_audit_log_lists_actions(client, seed):
    login(client, "itadmin")
    client.post(
        "/api/admin/labs",
        json={"code": "aud-lab", "name": "Audit Lab", "opens_at": "09:00", "closes_at": "17:00"},
        headers=csrf_headers(client),
    )
    data = client.get("/api/admin/audit-log").json()
    assert any(row["action"] == "add_lab" for row in data["items"])
