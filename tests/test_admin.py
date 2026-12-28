"""Admin route tests: RBAC, labs, numeric PCs, PC CSV import, students, staff, audit log."""

from __future__ import annotations

import io

from tests.conftest import csrf_headers, login, today


def test_admin_routes_require_it_admin(client, seed):
    login(client, "incharge1")
    assert client.get("/api/admin/labs").status_code == 403
    assert client.get("/api/admin/systems").status_code == 403
    assert client.get("/api/admin/audit-log").status_code == 403

    login(client, "csehod")
    assert client.get("/api/admin/departments").status_code == 403


def test_add_and_list_labs_and_duplicate(client, seed):
    login(client, "itadmin")
    res = client.post(
        "/api/admin/labs",
        json={
            "code": "cse-lab-2",
            "name": "CSE Lab 2",
            "department_code": "CSE",
            "opens_at": "09:00",
            "closes_at": "16:00",
        },
        headers=csrf_headers(client),
    )
    assert res.status_code == 200
    assert res.json()["code"] == "cse-lab-2"

    dup = client.post(
        "/api/admin/labs",
        json={
            "code": "cse-lab-2",
            "name": "Dup",
            "opens_at": "09:00",
            "closes_at": "16:00",
        },
        headers=csrf_headers(client),
    )
    assert dup.status_code == 409


def test_create_system_numeric_global_unique(client, seed):
    login(client, "itadmin")
    res = client.post(
        "/api/admin/systems",
        json={"lab_id": seed.cse_lab, "system_number": "1855"},
        headers=csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    assert res.json()["system_number"] == "1855"
    assert res.json()["lab_name"] == "CSE Lab 1"

    # Duplicate across another lab is rejected globally (409).
    dup = client.post(
        "/api/admin/systems",
        json={"lab_id": seed.ece_lab, "system_number": "1855"},
        headers=csrf_headers(client),
    )
    assert dup.status_code == 409

    # Non-numeric format rejected (422).
    bad = client.post(
        "/api/admin/systems",
        json={"lab_id": seed.cse_lab, "system_number": "PC-10"},
        headers=csrf_headers(client),
    )
    assert bad.status_code == 422


def test_import_systems_csv(client, seed):
    login(client, "itadmin")
    csv_data = (
        b"system_number,lab_code,active\n"
        b"1860,cse-lab-1,true\n"
        b"1860,ece-lab-1,true\n"  # duplicate updates same row cleanly
        b"1861,ece-lab-1,false\n"
        b"PC-99,cse-lab-1,true\n"  # invalid non-numeric
        b"1862,no-such-lab,true\n"  # unknown lab
    )
    res = client.post(
        "/api/admin/systems/import",
        files={"file": ("systems.csv", io.BytesIO(csv_data), "text/csv")},
        headers=csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["rows_added"] == 2
    assert body["rows_updated"] == 1
    assert body["rows_rejected"] == 2
    assert len(body["rejected_rows"]) == 2


def test_import_students_csv(client, seed):
    login(client, "itadmin")
    csv_data = (
        b"register_number,name,department_code,year\n"
        b"23CSE101,Divya,CSE,1\n"
        b"23CSE101,Divya K,CSE,2\n"
        b"BAD,No Dept,NOPE,1\n"
    )
    res = client.post(
        "/api/admin/students/import",
        files={"file": ("students.csv", io.BytesIO(csv_data), "text/csv")},
        headers=csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["rows_added"] == 1
    assert body["rows_updated"] == 1
    assert body["rows_rejected"] == 1


def test_add_staff_and_hod_requires_department(client, seed):
    login(client, "itadmin")
    bad = client.post(
        "/api/admin/staff",
        json={
            "username": "hod2",
            "name": "Bad HOD",
            "password": "password123",
            "role": "hod",
        },
        headers=csrf_headers(client),
    )
    assert bad.status_code == 422

    ok = client.post(
        "/api/admin/staff",
        json={
            "username": "inc2",
            "name": "Second Incharge",
            "password": "password123",
            "role": "lab_incharge",
            "lab_ids": [seed.cse_lab],
        },
        headers=csrf_headers(client),
    )
    assert ok.status_code == 200


def test_audit_log_filters_with_timezone_dates(client, seed):
    login(client, "itadmin")
    d = today()
    res = client.get(f"/api/admin/audit-log?date_from={d}&date_to={d}")
    assert res.status_code == 200
    assert res.json()["total"] >= 1
    assert res.json()["items"][0]["action"] == "login"
    assert client.get("/api/admin/departments").status_code == 200
