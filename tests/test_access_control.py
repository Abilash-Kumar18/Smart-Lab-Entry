"""Milestone 3: allow-list, security headers, CSRF."""

from __future__ import annotations

from tests.conftest import csrf_headers, login, make_entry


def test_allowed_address_reaches_routes(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/context").status_code == 200
    assert client.get("/healthz").status_code == 200


def test_blocked_address_gets_403_everywhere(blocked_client):
    for path in ["/", "/healthz", "/api/context", "/staff/login"]:
        res = blocked_client.get(path)
        assert res.status_code == 403, path


def test_spoofed_forwarded_for_cannot_bypass(blocked_client):
    res = blocked_client.get("/healthz", headers={"X-Forwarded-For": "127.0.0.1"})
    assert res.status_code == 403


def test_forwarded_for_trusted_from_proxy(client):
    # peer is 127.0.0.1 (trusted proxy); a blocked client is forwarded.
    res = client.get("/healthz", headers={"X-Forwarded-For": "8.8.8.8"})
    assert res.status_code == 403


def test_security_headers_present(client):
    res = client.get("/")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in res.headers["content-security-policy"]
    assert "script-src 'self'" in res.headers["content-security-policy"]


def test_staff_api_requires_login(client):
    assert client.get("/api/staff/entries").status_code == 401


def test_csrf_required_on_mutating_calls(client, seed):
    login(client, "itadmin")
    # No X-CSRF-Token header.
    res = client.patch("/api/staff/entries/1", json={"reason": "test"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "csrf_failed"


def test_wrong_csrf_token_rejected(client, seed):
    login(client, "itadmin")
    res = client.patch(
        "/api/staff/entries/1",
        json={"reason": "test"},
        headers={"X-CSRF-Token": "wrong"},
    )
    assert res.status_code == 403


def test_error_shape_is_consistent(client):
    res = make_entry(client, register_number="00NOPE000")
    body = res.json()
    assert set(body.keys()) == {"error"}
    assert set(body["error"].keys()) == {"code", "message"}


def test_login_then_csrf_works(client, seed):
    login(client, "itadmin")
    headers = csrf_headers(client)
    assert headers["X-CSRF-Token"]


def test_production_refuses_placeholder_secret_key():
    import secrets

    import pytest
    from pydantic import ValidationError

    from app.config import Settings

    for placeholder in ("dev-secret-change-me", "change-me-to-a-long-random-string", "short"):
        with pytest.raises(ValidationError):
            Settings(environment="production", secret_key=placeholder)

    real = Settings(environment="production", secret_key=secrets.token_urlsafe(48))
    assert real.environment == "production"
    # Local development keeps working with the default key.
    assert Settings().environment == "development"
