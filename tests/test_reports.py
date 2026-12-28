"""Report summary tests including the new `slot` dimension."""

from __future__ import annotations

from app.services import entries as entries_service
from tests.conftest import login, make_entry, new_client, open_moment


def _seed_entries(seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)
    c = new_client()
    assert make_entry(c, register_number=seed.student, system_number="1851", slots=["slot_1", "slot_2"]).status_code == 201
    assert make_entry(c, register_number=seed.ece_student, system_number="1901", slots=["slot_3"]).status_code == 201


def test_summary_by_lab_dept_day_and_slot(client, seed, monkeypatch):
    _seed_entries(seed, monkeypatch)
    login(client, "itadmin")

    lab_rows = client.get("/api/staff/reports/summary?dimension=lab").json()["rows"]
    assert len(lab_rows) == 2

    dept_rows = client.get("/api/staff/reports/summary?dimension=department").json()["rows"]
    assert len(dept_rows) == 2

    day_rows = client.get("/api/staff/reports/summary?dimension=day").json()["rows"]
    assert len(day_rows) == 1
    assert day_rows[0]["count"] == 3

    slot_rows = client.get("/api/staff/reports/summary?dimension=slot").json()["rows"]
    assert [r["count"] for r in slot_rows] == [1, 1, 1]
    assert "Slot 1" in slot_rows[0]["label"]


def test_summary_scoped_for_hod(client, seed, monkeypatch):
    _seed_entries(seed, monkeypatch)
    login(client, "csehod")
    rows = client.get("/api/staff/reports/summary?dimension=lab").json()["rows"]
    assert len(rows) == 1
    assert rows[0]["count"] == 2


def test_summary_forbidden_for_lab_incharge(client, seed):
    login(client, "incharge1")
    assert client.get("/api/staff/reports/summary?dimension=lab").status_code == 403


def test_summary_bad_dimension(client, seed):
    login(client, "itadmin")
    assert client.get("/api/staff/reports/summary?dimension=nope").status_code == 422
