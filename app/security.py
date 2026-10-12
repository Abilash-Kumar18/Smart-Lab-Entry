"""Security helpers: hashing, sessions, CSRF, IP allow-list and rate limiting."""

from __future__ import annotations

import hmac
import ipaddress
import secrets
import threading
import time
from collections import deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import settings

_ph = PasswordHasher()
_serializer = URLSafeTimedSerializer(settings.secret_key, salt="lr-session")


# --------------------------------------------------------------------------- #
# Passwords
# --------------------------------------------------------------------------- #
def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, ValueError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _ph.check_needs_rehash(password_hash)
    except (InvalidHashError, ValueError):
        return False


# --------------------------------------------------------------------------- #
# Session cookie (signed, not encrypted -> store only non-sensitive ids)
# --------------------------------------------------------------------------- #
def make_session(staff_id: int, role: str, csrf: str) -> str:
    return _serializer.dumps({"sid": staff_id, "role": role, "csrf": csrf})


def load_session(token: str) -> dict | None:
    try:
        return _serializer.loads(token, max_age=settings.session_max_age)
    except (BadSignature, SignatureExpired):
        return None


# --------------------------------------------------------------------------- #
# CSRF
# --------------------------------------------------------------------------- #
def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def check_csrf(token: str | None, expected: str | None) -> bool:
    if not token or not expected:
        return False
    return hmac.compare_digest(token, expected)


# --------------------------------------------------------------------------- #
# IP allow-list
# --------------------------------------------------------------------------- #
def _parse_nets(values: list[str]) -> list[ipaddress._BaseNetwork]:
    nets: list[ipaddress._BaseNetwork] = []
    for value in values:
        try:
            nets.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            continue
    return nets


_allowed_nets = _parse_nets(settings.allowed_net_list)
_trusted_proxies = _parse_nets(settings.trusted_proxy_list)


def client_ip(request: Request) -> str | None:
    """Return the real client IP.

    X-Forwarded-For is trusted only when the direct TCP peer is a known proxy
    (Caddy on 127.0.0.1). Otherwise the socket peer is used so a spoofed header
    cannot bypass the allow-list.
    """
    peer = request.client.host if request.client else None
    if peer:
        try:
            peer_addr = ipaddress.ip_address(peer)
        except ValueError:
            peer_addr = None
        if peer_addr is not None and any(peer_addr in n for n in _trusted_proxies):
            forwarded = request.headers.get("x-forwarded-for")
            if forwarded:
                first = forwarded.split(",")[0].strip()
                try:
                    return str(ipaddress.ip_address(first))
                except ValueError:
                    return peer
    return peer


def is_allowed(ip: str | None) -> bool:
    if ip is None:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in _allowed_nets)


# --------------------------------------------------------------------------- #
# Rate limiting (per cookie, in-process; one college IP is shared by everyone)
# --------------------------------------------------------------------------- #
class RateLimiter:
    """Fixed-window counter keyed by an arbitrary string (a cookie value)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and now - bucket[0] > window:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = RateLimiter()
