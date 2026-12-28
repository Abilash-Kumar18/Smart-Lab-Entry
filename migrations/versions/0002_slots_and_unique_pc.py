"""PRD v1.3: time_slots table, global unique numeric PC numbers, drop token_hash,
entries.slot_id FK, and entries.system_id NOT NULL.

Revision ID: 0002_slots_and_unique_pc
Revises: 0001_initial
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_slots_and_unique_pc"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


UPGRADE_STATEMENTS = [
    """
    CREATE TABLE time_slots (
      id         smallserial PRIMARY KEY,
      code       text NOT NULL UNIQUE,
      label      text NOT NULL,
      starts_at  time NOT NULL,
      ends_at    time NOT NULL,
      sort_order smallint NOT NULL DEFAULT 0,
      active     boolean NOT NULL DEFAULT true,
      CHECK (ends_at > starts_at)
    )
    """,
    """
    INSERT INTO time_slots (code, label, starts_at, ends_at, sort_order, active)
    VALUES
      ('slot_1', 'Slot 1 (09:00 - 10:40)', '09:00', '10:40', 1, true),
      ('slot_2', 'Slot 2 (10:55 - 12:30)', '10:55', '12:30', 2, true),
      ('slot_3', 'Slot 3 (13:30 - 16:00)', '13:30', '16:00', 3, true)
    ON CONFLICT (code) DO NOTHING
    """,
    "ALTER TABLE systems DROP CONSTRAINT IF EXISTS systems_lab_number_key",
    "ALTER TABLE systems DROP CONSTRAINT IF EXISTS systems_token_hash_key",
    "ALTER TABLE systems DROP COLUMN IF EXISTS token_hash",
    "ALTER TABLE systems ADD CONSTRAINT systems_system_number_key UNIQUE (system_number)",
    """
    ALTER TABLE systems
      ADD CONSTRAINT systems_number_numeric_check
      CHECK (system_number ~ '^[0-9]{1,6}$')
    """,
    "ALTER TABLE entries ADD COLUMN slot_id smallint REFERENCES time_slots(id)",
    "CREATE INDEX entries_slot_time_idx ON entries (slot_id, starts_at DESC) WHERE slot_id IS NOT NULL",
    "ALTER TABLE entries ALTER COLUMN system_id SET NOT NULL",
]

DOWNGRADE_STATEMENTS = [
    "ALTER TABLE entries ALTER COLUMN system_id DROP NOT NULL",
    "DROP INDEX IF EXISTS entries_slot_time_idx",
    "ALTER TABLE entries DROP COLUMN IF EXISTS slot_id",
    "ALTER TABLE systems DROP CONSTRAINT IF EXISTS systems_number_numeric_check",
    "ALTER TABLE systems DROP CONSTRAINT IF EXISTS systems_system_number_key",
    "ALTER TABLE systems ADD COLUMN token_hash text",
    "UPDATE systems SET token_hash = encode(sha256((id::text || ':' || system_number)::bytea), 'hex') WHERE token_hash IS NULL",
    "ALTER TABLE systems ALTER COLUMN token_hash SET NOT NULL",
    "ALTER TABLE systems ADD CONSTRAINT systems_token_hash_key UNIQUE (token_hash)",
    "ALTER TABLE systems ADD CONSTRAINT systems_lab_number_key UNIQUE (lab_id, system_number)",
    "DROP TABLE IF EXISTS time_slots",
]


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
