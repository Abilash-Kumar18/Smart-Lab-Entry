"""Student flow tests for PRD_Idea1.md v1.3."""

from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor

from app.services import entries as entries_service
from app.timeutil import slot_defaults_and_open, tz
from tests.conftest import make_entry, new_client, open_moment, today


def _at(hour: int, minute: int) -> dt.datetime:
    d = dt.datetime.now(tz()).date()
    return dt.datetime.combine(d, dt.time(hour, minute)).replace(tzinfo=tz())


def test_healthz(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/healthz").json() == {"status": "ok"}


def test_entry_form_loads(client, monkeypatch):
    monkeypatch.setattr("app.routers.student.now", open_moment)
    res = client.get("/")
    assert res.status_code == 200
    assert "Register number" in res.text
    assert "PC number" in res.text
    assert "Slot 1" in res.text


def test_slot_defaults_and_cutoff_rules():
    assert slot_defaults_and_open(_at(9, 15)) == (["slot_1", "slot_2"], True)
    assert slot_defaults_and_open(_at(12, 34)) == (["slot_1", "slot_2"], True)
    assert slot_defaults_and_open(_at(12, 35)) == ([], True)  # lunch start
    assert slot_defaults_and_open(_at(13, 29)) == ([], True)  # lunch end
    assert slot_defaults_and_open(_at(13, 30)) == (["slot_3"], True)
    assert slot_defaults_and_open(_at(15, 59)) == (["slot_3"], True)
    assert slot_defaults_and_open(_at(16, 0)) == ([], False)  # closed
    assert slot_defaults_and_open(_at(18, 30)) == ([], False)


def test_context_returns_slots_and_defaults(client, monkeypatch):
    monkeypatch.setattr("app.routers.student.now", lambda: _at(10, 0))
    data = client.get("/api/context").json()
    assert data["accepting_entries"] is True
    assert data["default_slots"] == ["slot_1", "slot_2"]
    assert len(data["time_slots"]) == 3


def test_context_after_1600_closed(client, monkeypatch):
    monkeypatch.setattr("app.routers.student.now", lambda: _at(16, 5))
    data = client.get("/api/context").json()
    assert data["accepting_entries"] is False
    assert data["default_slots"] == []


def test_autofill_returns_only_allowed_fields(client, seed):
    res = client.get(f"/api/students/{seed.student}")
    assert res.status_code == 200
    assert set(res.json().keys()) == {"register_number", "name", "department", "year"}
    assert res.json()["name"] == "Asha Rao"


def test_autofill_unknown_and_inactive_student(client, seed):
    assert client.get("/api/students/00NOPE000").status_code == 404
    assert client.get(f"/api/students/{seed.inactive_student}").status_code == 404


def test_pc_lookup_returns_only_number_and_lab(client, seed):
    res = client.get(f"/api/systems/{seed.system_num}")
    assert res.status_code == 200
    assert res.json() == {"system_number": "1851", "lab_name": "CSE Lab 1"}
    assert client.get(f"/api/systems/{seed.inactive_system_num}").status_code == 422
    assert client.get("/api/systems/9999").status_code == 422
    assert client.get("/api/systems/PC-01").status_code == 422


def test_valid_multi_slot_entry_saves_one_row_per_slot(client, seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)
    res = make_entry(
        client,
        register_number=seed.student,
        system_number=seed.system_num,
        slots=["slot_1", "slot_3"],
    )
    assert res.status_code == 201, res.text
    entries = res.json()["entries"]
    assert len(entries) == 2
    assert [e["slot_code"] for e in entries] == ["slot_1", "slot_3"]
    assert all(e["system_number"] == "1851" for e in entries)
    assert all(e["lab_name"] == "CSE Lab 1" for e in entries)
    assert entries[0]["starts_at"][:10] == today()
    assert "+05:30" in entries[0]["starts_at"]


def test_submit_after_1600_rejected(client, seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", lambda: _at(16, 0))
    res = make_entry(client, register_number=seed.student, system_number=seed.system_num)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "lab_closed"


def test_invalid_pc_or_duplicate_slots_rejected(client, seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)
    assert make_entry(client, register_number=seed.student, system_number="9999").status_code == 422
    assert make_entry(client, register_number=seed.student, system_number="PC01").status_code == 422
    assert make_entry(client, register_number=seed.student, system_number=seed.inactive_system_num).status_code == 422
    assert make_entry(client, register_number=seed.student, system_number="1851", slots=[]).status_code == 422
    assert (
        make_entry(
            client,
            register_number=seed.student,
            system_number="1851",
            slots=["slot_1", "slot_1"],
        ).status_code
        == 422
    )


def test_overlap_rolls_back_entire_multi_slot_submit(client, seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)
    assert make_entry(client, register_number=seed.student, slots=["slot_1"]).status_code == 201

    # Submitting slot_1 + slot_2 together must roll back BOTH (slot_2 must NOT be saved).
    res = make_entry(client, register_number=seed.student, slots=["slot_1", "slot_2"])
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "overlap"

    # Now slot_2 alone must still succeed.
    assert make_entry(client, register_number=seed.student, slots=["slot_2"]).status_code == 201


def test_simultaneous_submits_save_exactly_one(seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)

    def submit(_) -> int:
        c = new_client()
        return make_entry(c, register_number=seed.student, slots=["slot_1"]).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, range(2)))

    assert sorted(results) == [201, 409], results


def test_concurrent_overlap_burst_never_5xx(seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)

    def submit(_) -> int:
        c = new_client()
        return make_entry(c, register_number=seed.student, slots=["slot_1"]).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(submit, range(8)))

    assert results.count(201) == 1, results
    assert all(code in (201, 409) for code in results), results


def test_unknown_payload_fields_rejected(client, seed, monkeypatch):
    monkeypatch.setattr(entries_service, "now", open_moment)
    res = client.post(
        "/api/entries",
        json={
            "register_number": seed.student,
            "system_number": "1851",
            "slots": ["slot_1"],
            "is_admin": True,
        },
    )
    assert res.status_code == 422
