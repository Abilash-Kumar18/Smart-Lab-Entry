"""Milestone 4: staff area, scoping, edit/cancel and audit."""

from __future__ import annotations

import datetime as dt

from app.db import SessionLocal
from app.models import AuditLog, Lab
from app.timeutil import today as kol_today
from app.timeutil import tz as kol_tz
from tests.conftest import csrf_headers, login, make_entry, new_client


def _pc_client(pc_hash: str):
    c = new_client()
    c.cookies.set("lr_pc", pc_hash, domain="testserver.local")
    return c


def _make(seed, register: str, pc_hash: str, in_time="10:00", out_time="11:00") -> int:
    c = _pc_client(pc_hash)
    res = make_entry(c, register_number=register, in_time=in_time, out_time=out_time)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _audit_rows(entry_id: int) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(
            db.query(AuditLog).filter(AuditLog.entry_id == entry_id).all()
        )


def test_login_success_and_failure(client, seed):
    res = client.post(
        "/staff/login",
        json={"username": "itadmin", "password": "wrong"},
        headers={"Accept": "application/json"},
    )
    assert res.status_code == 401
    token = login(client, "incharge1")
    assert token


def test_login_page_redirects_when_signed_in(client, seed):
    login(client, "itadmin")
    res = client.get("/staff/login", follow_redirects=False)
    assert res.status_code == 303
    assert res.headers["location"] == "/staff/entries"


def test_lab_incharge_sees_only_own_lab(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    _make(seed, seed.ece_student, seed.ece_pc_hash)
    login(client, "incharge1")
    data = client.get("/api/staff/entries").json()
    labs = {item["lab_id"] for item in data["items"]}
    assert labs == {seed.cse_lab}
    assert data["total"] == 1


def test_ece_incharge_sees_only_ece(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    _make(seed, seed.ece_student, seed.ece_pc_hash)
    login(client, "eceincharge")
    data = client.get("/api/staff/entries").json()
    assert {i["lab_id"] for i in data["items"]} == {seed.ece_lab}


def test_it_admin_sees_all(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    _make(seed, seed.ece_student, seed.ece_pc_hash)
    login(client, "itadmin")
    data = client.get("/api/staff/entries").json()
    assert data["total"] == 2


def test_hod_sees_only_own_department(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    _make(seed, seed.ece_student, seed.ece_pc_hash)
    login(client, "csehod")
    data = client.get("/api/staff/entries").json()
    assert {i["lab_id"] for i in data["items"]} == {seed.cse_lab}


def test_filter_by_register_number(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    _make(seed, seed.other, seed.system_pc_hash, "12:00", "13:00")
    login(client, "itadmin")
    data = client.get(f"/api/staff/entries?register_number={seed.other}").json()
    assert data["total"] == 1
    assert data["items"][0]["register_number"] == seed.other


def test_filter_by_system(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    login(client, "itadmin")
    data = client.get(f"/api/staff/entries?system_id={seed.system}").json()
    assert data["total"] == 1


def test_csv_export(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    login(client, "itadmin")
    res = client.get("/api/staff/entries/export.csv")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert "Asha Rao" in res.text
    assert "Sno,Register number" in res.text


def test_scope_leak_export(client, seed):
    _make(seed, seed.ece_student, seed.ece_pc_hash)
    login(client, "incharge1")
    res = client.get("/api/staff/entries/export.csv")
    assert "Chitra" not in res.text


def test_live_view(client, seed, monkeypatch):
    # Widen the seeded lab's hours so an entry covering the whole day is valid,
    # then freeze "now" at midday IST so the live query (entries in progress
    # now) is deterministic regardless of the time the suite runs at.
    with SessionLocal() as db:
        lab = db.get(Lab, seed.cse_lab)
        lab.opens_at = dt.time(0, 0)
        lab.closes_at = dt.time(23, 59)
        db.commit()

    fixed_now = dt.datetime.combine(kol_today(), dt.time(12, 0), tzinfo=kol_tz())
    monkeypatch.setattr("app.services.reports.now", lambda: fixed_now)

    _make(seed, seed.student, seed.system_pc_hash, "00:00", "23:00")
    login(client, "itadmin")
    data = client.get("/api/staff/live").json()
    assert len(data["labs"]) == 1


def test_live_forbidden_for_hod(client, seed):
    login(client, "csehod")
    assert client.get("/api/staff/live").status_code == 403


def test_conflicts_detects_two_students_one_system(client, seed):
    _make(seed, seed.student, seed.system_pc_hash, "10:00", "11:00")
    _make(seed, seed.other, seed.system_pc_hash, "10:30", "11:30")
    login(client, "itadmin")
    data = client.get("/api/staff/conflicts").json()
    assert data["count"] == 1


def test_system_history(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    login(client, "itadmin")
    data = client.get(f"/api/staff/systems/{seed.system}/history").json()
    assert data["total"] == 1
    assert data["items"][0]["register_number"] == seed.student


def test_system_history_scope_leak(client, seed):
    login(client, "incharge1")
    res = client.get(f"/api/staff/systems/{seed.ece_system}/history")
    assert res.status_code == 403


def test_edit_entry_requires_reason_and_writes_audit(client, seed):
    entry_id = _make(seed, seed.student, seed.system_pc_hash)
    login(client, "incharge1")
    res = client.patch(
        f"/api/staff/entries/{entry_id}",
        json={"in_time": "10:00", "out_time": "12:00", "reason": "student stayed late"},
        headers=csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    rows = _audit_rows(entry_id)
    assert len(rows) == 1
    assert rows[0].action == "edit_entry"
    assert rows[0].reason == "student stayed late"


def test_cancel_entry_requires_reason_and_writes_audit(client, seed):
    entry_id = _make(seed, seed.student, seed.system_pc_hash)
    login(client, "incharge1")
    res = client.post(
        f"/api/staff/entries/{entry_id}/cancel",
        json={"reason": "no show"},
        headers=csrf_headers(client),
    )
    assert res.status_code == 200
    assert res.json()["status"] == "cancelled"
    rows = _audit_rows(entry_id)
    assert rows[0].action == "cancel_entry"


def test_scope_leak_cannot_edit_other_lab(client, seed):
    entry_id = _make(seed, seed.ece_student, seed.ece_pc_hash)
    login(client, "incharge1")
    res = client.patch(
        f"/api/staff/entries/{entry_id}",
        json={"out_time": "12:00", "reason": "nope"},
        headers=csrf_headers(client),
    )
    assert res.status_code == 403


def test_logout(client, seed):
    login(client, "itadmin")
    res = client.post("/staff/logout", headers=csrf_headers(client))
    assert res.status_code == 200
    assert client.get("/api/staff/entries").status_code == 401
