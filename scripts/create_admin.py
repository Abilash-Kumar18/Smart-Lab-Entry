"""Create the first IT admin account.

Usage:
    python scripts/create_admin.py --username admin --name "IT Admin" [--password ...]
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.models import StaffUser  # noqa: E402
from app.security import hash_password  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an IT admin account")
    parser.add_argument("--username", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--password", default=None, help="Prompted if not given")
    args = parser.parse_args()

    password = args.password or getpass.getpass("Password: ")
    if len(password) < 8:
        print("Password must be at least 8 characters", file=sys.stderr)
        return 1

    with SessionLocal() as db:
        existing = db.scalar(select(StaffUser).where(StaffUser.username == args.username))
        if existing is not None:
            existing.password_hash = hash_password(password)
            existing.role = "it_admin"
            existing.active = True
            db.commit()
            print(f"Updated existing staff '{args.username}' to IT admin")
            return 0
        db.add(
            StaffUser(
                username=args.username,
                name=args.name,
                password_hash=hash_password(password),
                role="it_admin",
                active=True,
            )
        )
        db.commit()
    print(f"Created IT admin '{args.username}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
