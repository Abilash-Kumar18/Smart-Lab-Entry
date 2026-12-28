"""Staff routes: login, RBAC (HOD read-only), filters, export, edit PC/time, cancel, live, conflicts."""

from __future__ import annotations

import datetime as dt

from app.services import entries as entries_service
from app.timeutil import tz
from tests.conftest import csrf_headers, login, make_entry, new_client, open_moment


def _seed_entries(seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)
    c = new_client()
    r1 = make_entry(c, register_number=seed.student, system_number=seed.system_num, slots=["slot_1"])
    r2 = make_entry(c, register_number=seed.ece_student, system_number=seed.ece_system_num, slots=["slot_1"])
    assert r1.status_code == 201 and r2.status_code == 201
    return r1.json()["entries"][0]["id"], r2.json()["entries"][0]["id"]


def test_login_success_and_failure(client, seed):
    bad = client.post(
        "/staff/login",
        json={"username": "itadmin", "password": "wrong"},
        headers={"Accept": "application/json"},
    )
    assert bad.status_code == 401
    login(client, "itadmin")
    assert client.get("/staff/login", follow_redirects=False).status_code == 303


def test_role_scoping_and_pc_number_filter(client, seed, monkeypatch):
    _seed_entries(seed, monkeypatch)

    login(client, "incharge1")
    cse_items = client.get("/api/staff/entries").json()["items"]
    assert len(cse_items) == 1
    assert cse_items[0]["system_number"] == "1851"

    filtered = client.get("/api/staff/entries?system_number=1851").json()["items"]
    assert len(filtered) == 1
    assert client.get("/api/staff/entries?system_number=1901").json()["items"] == []
    assert client.get(f"/api/staff/entries?slot_id={seed.slot_1_id}").json()["total"] == 1


def test_it_admin_sees_all_and_csv_export(client, seed, monkeypatch):
    _seed_entries(seed, monkeypatch)
    login(client, "itadmin")
    assert client.get("/api/staff/entries").json()["total"] == 2
    csv_res = client.get("/api/staff/entries/export.csv")
    assert csv_res.status_code == 200
    assert "PC number,Slot" in csv_res.text
    assert "1851" in csv_res.text and "1901" in csv_res.text


def test_hod_is_read_only(client, seed, monkeypatch):
    cse_id, _ = _seed_entries(seed, monkeypatch)
    login(client, "csehod")

    # Can read own department's lab entries.
    assert client.get("/api/staff/entries").json()["total"] == 1

    # Cannot edit or cancel entries (403).
    edit_res = client.patch(
        f"/api/staff/entries/{cse_id}",
        json={"system_number": seed.system_2_num, "reason": "trying edit"},
        headers=csrf_headers(client),
    )
    assert edit_res.status_code == 403

    cancel_res = client.post(
        f"/api/staff/entries/{cse_id}/cancel",
        json={"reason": "trying cancel"},
        headers=csrf_headers(client),
    )
    assert cancel_res.status_code == 403


def test_incharge_can_edit_pc_number_and_times_audited(client, seed, monkeypatch):
    cse_id, ece_id = _seed_entries(seed, monkeypatch)
    login(client, "incharge1")

    res = client.patch(
        f"/api/staff/entries/{cse_id}",
        json={
            "system_number": seed.system_2_num,
            "in_time": "09:15",
            "out_time": "10:40",
            "reason": "student mistyped PC number",
        },
        headers=csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["system_number"] == "1852"
    assert body["slot_id"] is None  # custom time no longer matches fixed slot

    # Cannot move entry into a lab they are not assigned to.
    cross = client.patch(
        f"/api/staff/entries/{cse_id}",
        json={"system_number": seed.ece_system_num, "reason": "wrong lab"},
        headers=csrf_headers(client),
    )
    assert cross.status_code == 403

    # Cannot edit another lab's entry.
    other = client.patch(
        f"/api/staff/entries/{ece_id}",
        json={"reason": "unauthorized"},
        headers=csrf_headers(client),
    )
    assert other.status_code == 403

    # Verify before/after diff written to audit_log.
    login(client, "itadmin")
    logs = client.get(f"/api/admin/audit-log?entry_id={cse_id}").json()["items"]
    assert logs and logs[0]["action"] == "edit_entry"
    assert logs[0]["details"]["system_number"] == {"from": "1851", "to": "1852"}


def test_cancel_entry_and_already_cancelled(client, seed, monkeypatch):
    cse_id, _ = _seed_entries(seed, monkeypatch)
    login(client, "incharge1")
    r1 = client.post(
        f"/api/staff/entries/{cse_id}/cancel",
        json={"reason": "left immediately"},
        headers=csrf_headers(client),
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "cancelled"
    r2 = client.post(
        f"/api/staff/entries/{cse_id}/cancel",
        json={"reason": "duplicate"},
        headers=csrf_headers(client),
    )
    assert r2.status_code == 409


def test_conflicts_reports_system_number_and_lab_name(client, seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)
    c = new_client()
    assert make_entry(c, register_number=seed.student, system_number="1851", slots=["slot_1"]).status_code == 201
    assert make_entry(c, register_number=seed.other, system_number="1851", slots=["slot_1"]).status_code == 201

    login(client, "incharge1")
    data = client.get("/api/staff/conflicts").json()
    assert data["count"] == 1
    assert data["items"][0]["system_number"] == "1851"
    assert data["items"][0]["lab_name"] == "CSE Lab 1"


def test_live_view_and_hod_forbidden(client, seed, monkeypatch):
    _seed_entries(seed, monkeypatch)
    d = dt.datetime.now(tz()).date()
    monkeypatch.setattr(
        "app.services.reports.now",
        lambda: dt.datetime.combine(d, dt.time(9, 30)).replace(tzinfo=tz()),
    )
    login(client, "incharge1")
    res = client.get("/api/staff/live")
    assert res.status_code == 200
    assert len(res.json()["labs"]) == 1

    login(client, "csehod")
    assert client.get("/api/staff/live").status_code == 403


def test_system_history_and_logout(client, seed, monkeypatch):
    _seed_entries(seed, monkeypatch)
    login(client, "incharge1")
    hist = client.get(f"/api/staff/systems/{seed.system}/history")
    assert hist.status_code == 200
    assert hist.json()["system_number"] == "1851"
    assert hist.json()["total"] == 1

    assert client.get(f"/api/staff/systems/{seed.ece_system}/history").status_code == 403

    out = client.post("/staff/logout", headers=csrf_headers(client))
    assert out.status_code in (200, 303)
