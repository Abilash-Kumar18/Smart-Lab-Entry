"""Milestone 2: student flow, FR-1 to FR-8."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from tests.conftest import make_entry, new_client, today


def _pc_client(seed):
    c = new_client()
    c.cookies.set("lr_pc", seed.system_pc_hash, domain="testserver.local")
    return c


def test_healthz(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/healthz").json() == {"status": "ok"}


def test_entry_form_loads(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "Register number" in res.text


def test_pc_code_link_sets_cookie_and_redirects(client, seed):
    res = client.get(f"/?s={seed.raw_pc}", follow_redirects=False)
    assert res.status_code == 303
    assert res.headers["location"] == "/"
    assert client.cookies.get("lr_pc") == seed.system_pc_hash


def test_lab_link_sets_cookie_and_redirects(client, seed):
    res = client.get(f"/?l={seed.cse_lab_code}", follow_redirects=False)
    assert res.status_code == 303
    assert client.cookies.get("lr_lab") == seed.cse_lab_code


def test_context_with_pc(seed):
    c = _pc_client(seed)
    data = c.get("/api/context").json()
    assert data["system_number"] == "PC-01"
    assert data["is_laptop"] is False
    assert data["lab_code"] == seed.cse_lab_code
    assert data["opens_at"] == "09:00"


def test_context_laptop_without_lab_lists_labs(client, seed):
    data = client.get("/api/context").json()
    assert data["is_laptop"] is True
    assert data["lab_code"] is None
    assert len(data["labs"]) == 2


def test_autofill_returns_only_allowed_fields(client, seed):
    res = client.get(f"/api/students/{seed.student}")
    assert res.status_code == 200
    assert set(res.json().keys()) == {"register_number", "name", "department", "year"}
    assert res.json()["name"] == "Asha Rao"


def test_autofill_unknown_student(client):
    assert client.get("/api/students/00NOPE000").status_code == 404


def test_autofill_inactive_student(client, seed):
    assert client.get(f"/api/students/{seed.inactive_student}").status_code == 404


def test_valid_entry(seed):
    c = _pc_client(seed)
    res = make_entry(c, register_number=seed.student)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["register_number"] == seed.student
    assert body["student_name"] == "Asha Rao"
    assert body["system_number"] == "PC-01"
    assert body["department_name"] == "Computer Science"
    assert body["id"] > 0


def test_unknown_student_blocked(seed):
    c = _pc_client(seed)
    assert make_entry(c, register_number="00NOPE000").status_code == 404


def test_out_before_in_rejected(seed):
    c = _pc_client(seed)
    res = make_entry(c, register_number=seed.student, in_time="14:00", out_time="13:00")
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "bad_times"


def test_outside_lab_hours_rejected(seed):
    c = _pc_client(seed)
    res = make_entry(c, register_number=seed.student, in_time="08:00", out_time="09:30")
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "outside_lab_hours"


def test_overlap_with_own_entry(seed):
    c = _pc_client(seed)
    assert make_entry(c, register_number=seed.student, in_time="10:00", out_time="11:00").status_code == 201
    res = make_entry(c, register_number=seed.student, in_time="10:30", out_time="11:30")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "overlap"


def test_adjacent_slots_do_not_overlap(seed):
    c = _pc_client(seed)
    assert make_entry(c, register_number=seed.student, in_time="10:00", out_time="11:00").status_code == 201
    res = make_entry(c, register_number=seed.student, in_time="11:00", out_time="12:00")
    assert res.status_code == 201


def test_simultaneous_submits_save_exactly_one(seed):
    first = _pc_client(seed)
    second = _pc_client(seed)
    payload = {"register_number": seed.student, "in_time": "10:00", "out_time": "11:00"}

    def submit(c) -> int:
        return c.post("/api/entries", json=payload).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, [first, second]))

    assert sorted(results) == [201, 409], results


def test_concurrent_overlap_burst_never_5xx(seed):
    """A burst of overlapping submits returns only 201/409.

    PostgreSQL can abort one transaction with a deadlock (40P01) while two
    inserts race on the same exclusion-constraint locks; the app must turn
    that into a 409 conflict, never a 500.
    """

    def submit(_) -> int:
        c = new_client()
        c.cookies.set("lr_pc", seed.system_pc_hash, domain="testserver.local")
        return make_entry(
            c,
            register_number=seed.student,
            in_time="10:00",
            out_time="11:00",
        ).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(submit, range(8)))

    assert results.count(201) == 1, results
    assert all(code in (201, 409) for code in results), results
    assert 500 not in results


def test_unknown_payload_fields_rejected(seed):
    """extra='forbid': an undeclared field is a 422, never silently stored."""
    res = _pc_client(seed).post(
        "/api/entries",
        json={
            "register_number": seed.student,
            "in_time": "10:00",
            "out_time": "11:00",
            "is_admin": True,
        },
    )
    assert res.status_code == 422


def test_laptop_with_lab_code_saves_without_system(seed):
    res = make_entry(
        new_client(),
        register_number=seed.student,
        lab_code=seed.cse_lab_code,
    )
    assert res.status_code == 201, res.text
    assert res.json()["system_id"] is None
    assert res.json()["system_number"] == "Laptop"
    assert res.json()["lab_id"] == seed.cse_lab


def test_laptop_without_lab_is_rejected(client, seed):
    res = make_entry(client, register_number=seed.student)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "lab_required"


def test_invalid_pc_code_rejected(seed):
    c = new_client()
    c.cookies.set("lr_pc", "not-a-valid-hash", domain="testserver.local")
    res = make_entry(c, register_number=seed.student)
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "invalid_pc_code"


def test_inactive_system_rejected(seed):
    c = new_client()
    c.cookies.set("lr_pc", seed.inactive_pc_hash, domain="testserver.local")
    res = make_entry(c, register_number=seed.student)
    assert res.status_code == 403


def test_times_use_today_and_india_kolkata(seed):
    c = _pc_client(seed)
    body = make_entry(c, register_number=seed.student, in_time="10:00", out_time="11:00").json()
    assert body["starts_at"][:10] == today()
    assert "+05:30" in body["starts_at"]
