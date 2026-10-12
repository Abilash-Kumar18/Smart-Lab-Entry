"""Milestone 6: reports."""

from __future__ import annotations

from tests.conftest import login, make_entry, new_client


def _pc_client(pc_hash: str):
    c = new_client()
    c.cookies.set("lr_pc", pc_hash, domain="testserver.local")
    return c


def _make(seed, register: str, pc_hash: str, in_time="10:00", out_time="11:00") -> None:
    res = make_entry(_pc_client(pc_hash), register_number=register, in_time=in_time, out_time=out_time)
    assert res.status_code == 201, res.text


def test_summary_by_lab(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    _make(seed, seed.ece_student, seed.ece_pc_hash)
    login(client, "itadmin")
    data = client.get("/api/staff/reports/summary?dimension=lab").json()
    assert len(data["rows"]) == 2
    assert sum(r["count"] for r in data["rows"]) == 2
    assert all(r["hours"] == 1.0 for r in data["rows"])


def test_summary_by_department(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    login(client, "itadmin")
    data = client.get("/api/staff/reports/summary?dimension=department").json()
    assert len(data["rows"]) == 1
    assert data["rows"][0]["count"] == 1


def test_summary_by_day(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    login(client, "itadmin")
    data = client.get("/api/staff/reports/summary?dimension=day").json()
    assert len(data["rows"]) == 1


def test_summary_scoped_for_hod(client, seed):
    _make(seed, seed.student, seed.system_pc_hash)
    _make(seed, seed.ece_student, seed.ece_pc_hash)
    login(client, "csehod")
    data = client.get("/api/staff/reports/summary?dimension=lab").json()
    assert len(data["rows"]) == 1
    assert data["rows"][0]["count"] == 1


def test_summary_forbidden_for_lab_incharge(client, seed):
    login(client, "incharge1")
    assert client.get("/api/staff/reports/summary").status_code == 403


def test_summary_bad_dimension(client, seed):
    login(client, "itadmin")
    res = client.get("/api/staff/reports/summary?dimension=nope")
    assert res.status_code == 422
