"""Application configuration loaded from environment variables / .env."""

from __future__ import annotations

import re
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    app_name: str = "Smart Lab Entry Register"
    # "development" locally; the server's .env sets "production".
    environment: str = "development"
    database_url: str = (
        "postgresql+psycopg://labregister:labregister@127.0.0.1:5432/labregister"
    )
    secret_key: str = "dev-secret-change-me"

    # Comma separated CIDRs allowed to reach any route, including /healthz.
    allowed_nets: str = "127.0.0.1/32,::1/128"
    # Only trust X-Forwarded-For when the direct TCP peer is one of these.
    trusted_proxies: str = "127.0.0.1,::1"

    lab_domain: str = "localhost"
    timezone: str = "Asia/Kolkata"

    # Slot default-selection rules and daily cutoff (24-hour HH:MM in TIMEZONE).
    # Before morning_cutoff  -> Slot 1 + Slot 2 pre-checked
    # morning_cutoff..lunch  -> none pre-checked (lunch window)
    # afternoon_start..close -> Slot 3 pre-checked
    # At/after closes_at     -> student submissions closed
    morning_cutoff: str = "12:35"
    afternoon_start: str = "13:30"
    entry_closes_at: str = "16:00"

    # Globally unique numeric PC number format (e.g. 1851, 1852, 1853).
    pc_number_pattern: str = r"^[0-9]{1,6}$"

    # Cookies (no PC/lab identity cookies; lr_did is only for per-browser rate limits).
    session_cookie: str = "lr_session"
    device_cookie: str = "lr_did"
    cookie_secure: bool = True
    session_max_age: int = 60 * 60 * 12  # staff session: 12 hours
    device_cookie_max_age: int = 60 * 60 * 24 * 365

    # Per-cookie rate limits (requests per minute). Many PCs may share one IP/NAT.
    autofill_rate: int = 20
    pc_lookup_rate: int = 30
    submit_rate: int = 10

    page_size_default: int = 50
    page_size_max: int = 200

    # CSV import limits.
    max_import_bytes: int = 5 * 1024 * 1024

    debug: bool = False
    log_level: str = "INFO"

    @model_validator(mode="after")
    def production_needs_a_real_secret(self) -> Settings:
        """Refuse to run in production with an unset or placeholder secret key."""
        placeholders = {"dev-secret-change-me", "change-me-to-a-long-random-string"}
        if self.environment == "production" and (
            self.secret_key in placeholders or len(self.secret_key) < 16
        ):
            raise ValueError(
                "SECRET_KEY must be set to a long random value in production; "
                'generate one with: python -c "import secrets; '
                'print(secrets.token_urlsafe(48))"'
            )
        return self

    @model_validator(mode="after")
    def valid_cutoff_order(self) -> Settings:
        """Validate HH:MM format and logical ordering of slot cutoff settings."""
        time_re = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
        for field_name in ("morning_cutoff", "afternoon_start", "entry_closes_at"):
            val = getattr(self, field_name)
            if not time_re.match(val):
                raise ValueError(f"{field_name} must be HH:MM in 24-hour format")
        if not (self.morning_cutoff < self.afternoon_start < self.entry_closes_at):
            raise ValueError(
                "Expected MORNING_CUTOFF < AFTERNOON_START < ENTRY_CLOSES_AT"
            )
        re.compile(self.pc_number_pattern)
        return self

    @property
    def allowed_net_list(self) -> list[str]:
        return [n.strip() for n in self.allowed_nets.split(",") if n.strip()]

    @property
    def trusted_proxy_list(self) -> list[str]:
        return [n.strip() for n in self.trusted_proxies.split(",") if n.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
