"""initial schema (PRD "Database schema and indexes" exactly)

Revision ID: 0001_initial
Revises:
Create Date: 2026-10-12
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


UPGRADE_STATEMENTS = [
    "CREATE EXTENSION IF NOT EXISTS btree_gist",
    """
    CREATE TABLE departments (
      id    smallserial PRIMARY KEY,
      code  text NOT NULL UNIQUE,
      name  text NOT NULL
    )
    """,
    """
    CREATE TABLE students (
      register_number text PRIMARY KEY,
      name            text NOT NULL,
      department_id   smallint NOT NULL REFERENCES departments(id),
      year            smallint NOT NULL CHECK (year BETWEEN 1 AND 6),
      active          boolean NOT NULL DEFAULT true,
      created_at      timestamptz NOT NULL DEFAULT now(),
      updated_at      timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE labs (
      id            smallserial PRIMARY KEY,
      code          text NOT NULL UNIQUE,
      name          text NOT NULL,
      department_id smallint REFERENCES departments(id),
      opens_at      time NOT NULL,
      closes_at     time NOT NULL,
      active        boolean NOT NULL DEFAULT true,
      CHECK (closes_at > opens_at)
    )
    """,
    """
    CREATE TABLE systems (
      id            serial PRIMARY KEY,
      lab_id        smallint NOT NULL REFERENCES labs(id),
      system_number text NOT NULL,
      token_hash    text NOT NULL UNIQUE,
      active        boolean NOT NULL DEFAULT true,
      created_at    timestamptz NOT NULL DEFAULT now(),
      UNIQUE (lab_id, system_number)
    )
    """,
    """
    CREATE TABLE staff_users (
      id            serial PRIMARY KEY,
      username      text NOT NULL UNIQUE,
      name          text NOT NULL,
      password_hash text NOT NULL,
      role          text NOT NULL CHECK (role IN ('lab_incharge', 'hod', 'it_admin')),
      department_id smallint REFERENCES departments(id),
      active        boolean NOT NULL DEFAULT true,
      last_login_at timestamptz,
      created_at    timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE staff_labs (
      staff_id integer  NOT NULL REFERENCES staff_users(id) ON DELETE CASCADE,
      lab_id   smallint NOT NULL REFERENCES labs(id),
      PRIMARY KEY (staff_id, lab_id)
    )
    """,
    """
    CREATE TABLE entries (
      id              bigserial PRIMARY KEY,
      register_number text        NOT NULL REFERENCES students(register_number),
      student_name    text        NOT NULL,
      department_id   smallint    NOT NULL REFERENCES departments(id),
      student_year    smallint    NOT NULL,
      lab_id          smallint    NOT NULL REFERENCES labs(id),
      system_id       integer     REFERENCES systems(id),
      starts_at       timestamptz NOT NULL,
      ends_at         timestamptz NOT NULL,
      status          text        NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled')),
      source_ip       inet,
      created_at      timestamptz NOT NULL DEFAULT now(),
      updated_at      timestamptz NOT NULL DEFAULT now(),
      CHECK (ends_at > starts_at),
      EXCLUDE USING gist (register_number WITH =, tstzrange(starts_at, ends_at) WITH &&)
        WHERE (status = 'active')
    )
    """,
    """
    CREATE TABLE audit_log (
      id         bigserial PRIMARY KEY,
      staff_id   integer REFERENCES staff_users(id),
      entry_id   bigint  REFERENCES entries(id),
      action     text NOT NULL,
      reason     text,
      details    jsonb,
      source_ip  inet,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE student_imports (
      id            serial PRIMARY KEY,
      staff_id      integer NOT NULL REFERENCES staff_users(id),
      filename      text NOT NULL,
      rows_added    integer NOT NULL,
      rows_updated  integer NOT NULL,
      rows_rejected integer NOT NULL,
      created_at    timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX entries_lab_time_idx     ON entries (lab_id, starts_at DESC)",
    "CREATE INDEX entries_system_time_idx  ON entries (system_id, starts_at DESC) WHERE system_id IS NOT NULL",
    "CREATE INDEX entries_student_time_idx ON entries (register_number, starts_at DESC)",
    "CREATE INDEX entries_dept_time_idx    ON entries (department_id, starts_at DESC)",
    (
        "CREATE INDEX entries_system_overlap_idx ON entries USING gist "
        "(system_id, tstzrange(starts_at, ends_at)) "
        "WHERE system_id IS NOT NULL AND status = 'active'"
    ),
    "CREATE INDEX audit_log_entry_idx      ON audit_log (entry_id) WHERE entry_id IS NOT NULL",
    "CREATE INDEX audit_log_created_idx    ON audit_log (created_at DESC)",
]

DOWNGRADE_STATEMENTS = [
    "DROP TABLE IF EXISTS student_imports",
    "DROP TABLE IF EXISTS audit_log",
    "DROP TABLE IF EXISTS entries",
    "DROP TABLE IF EXISTS staff_labs",
    "DROP TABLE IF EXISTS staff_users",
    "DROP TABLE IF EXISTS systems",
    "DROP TABLE IF EXISTS labs",
    "DROP TABLE IF EXISTS students",
    "DROP TABLE IF EXISTS departments",
]


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
