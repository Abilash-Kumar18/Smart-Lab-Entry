"""System (PC) token generation, rotation and startup-script rendering."""

from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import hash_token
from app.errors import ApiError
from app.models import Lab, System


def new_token() -> str:
    return secrets.token_urlsafe(32)


def create_system(db: Session, lab_id: int, system_number: str) -> tuple[System, str]:
    lab = db.get(Lab, lab_id)
    if lab is None:
        raise ApiError(404, "unknown_lab", "Lab not found")
    number = system_number.strip().upper()
    if not number:
        raise ApiError(422, "bad_system_number", "System number is required")
    raw = new_token()
    system = System(
        lab_id=lab_id,
        system_number=number,
        token_hash=hash_token(raw),
        active=True,
    )
    db.add(system)
    db.flush()
    return system, raw


def rotate_code(db: Session, system: System) -> str:
    raw = new_token()
    system.token_hash = hash_token(raw)
    system.active = True
    db.flush()
    return raw


def find_by_token(db: Session, raw_code: str) -> System | None:
    return db.scalar(select(System).where(System.token_hash == hash_token(raw_code)))


def startup_link(raw_code: str, lab_code: str | None = None) -> str:
    base = f"https://{settings.lab_domain}/"
    if raw_code:
        return f"{base}?s={raw_code}"
    return f"{base}?l={lab_code}"


def startup_script(os_name: str, raw_code: str) -> str:
    link = startup_link(raw_code)
    if os_name == "linux":
        return (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Lab Register\n"
            f'Exec=xdg-open "{link}"\n'
            "X-GNOME-Autostart-enabled=true\n"
        )
    if os_name == "windows":
        return f'@echo off\nstart "" "{link}"\n'
    raise ApiError(422, "bad_os", "os must be 'windows' or 'linux'")
