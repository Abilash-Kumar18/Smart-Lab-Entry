# Smart Lab Entry Register

A campus-only web application that replaces handwritten college lab registers,
built against [`PRD_Idea1.md`](PRD_Idea1.md) (**v1.3**).

Every lab PC opens **one fixed URL** (`https://labs.<college-domain>/`) via the
college captive portal post-login redirect. There are **no PC startup scripts,
no PC codes, no lab dropdown, and no per-PC static IPs**. Students enter their
**register number** and globally unique **numeric PC number** (e.g., `1852`),
verify the pre-selected period slot checkboxes, and submit.

---

## Key Features

- **Fixed-URL student form (`/`):** Autofills name, department, and year from
  register number; validates numeric PC number against active systems and
  resolves the lab automatically.
- **Period slots with smart defaults (`Asia/Kolkata`):**
  - `slot_1` — `09:00 – 10:40` (first two periods before break)
  - `slot_2` — `10:55 – 12:30` (two periods after break, before lunch)
  - `slot_3` — `13:30 – 16:00` (three periods after lunch)
  - Pre-checked automatically: **before `12:35`** → Slot 1 + Slot 2,
    **`12:35–13:29`** → none (lunch window), **`13:30–15:59`** → Slot 3,
    **`16:00` onward** → closed (`422 lab_closed`).
- **Atomic multi-slot storage:** Saves one row per checked slot inside a single
  PostgreSQL transaction (breaks and lunch are never counted as lab hours).
  Concurrent/overlapping submits for one student are blocked by a GiST
  exclusion constraint (`23P01` / `40P01` → `409 overlap`).
- **Role-based staff & admin portal (`/staff/login`):**
  - **`lab_incharge`:** assigned labs — search, CSV export, live view, PC
    conflict warnings, edit times and/or PC number, and cancel with required
    reason (audited).
  - **`hod`:** department labs — **read-only** search, CSV export, and summary
    reports (`403` on edit/cancel).
  - **`it_admin`:** all labs — full access plus student CSV import, PC CSV
    import, labs/systems/staff management, and audit log.

---

## Project Layout

```text
app/
  main.py, config.py, db.py, deps.py, errors.py, middleware.py,
  models.py, schemas.py, security.py, templating.py, timeutil.py
  routers/    health.py, student.py, staff.py, admin.py
  services/   audit.py, entries.py, reports.py, students.py, systems.py
  templates/  base.html, base_staff.html, student_entry.html, staff_*.html, admin.html
  static/     css/app.css, js/{app.js, staff.js, htmx.min.js}
migrations/   versions/0001_initial_schema.py, 0002_slots_and_unique_pc.py
scripts/      create_admin.py, seed_demo.py
deploy/       Caddyfile, env.example, backup-linux.sh, systemd/, Windows scripts
tests/        conftest.py + 5 pytest modules (real PostgreSQL 16)
```

---

## Quick Start (Local Development)

### Prerequisites
- **Python 3.12 or 3.13** (recommended for pinned binary wheels; `tzdata` is
  included in `requirements.txt` for Windows `ZoneInfo("Asia/Kolkata")`)
- **PostgreSQL 16** running on `127.0.0.1:5432`

### 1. Create databases and role
In `psql` as the `postgres` superuser:

```sql
CREATE USER labregister WITH PASSWORD 'labregister';
CREATE DATABASE labregister OWNER labregister;
CREATE DATABASE labregister_test OWNER labregister;
```

### 2. Install dependencies and configure `.env`

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

*(Or with [`uv`](https://docs.astral.sh/uv/): `uv venv --python 3.12 .venv` and
`uv pip install --python .venv\Scripts\python.exe -r requirements.txt pytest httpx ruff`.)*

### 3. Migrate and seed demo data

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts\seed_demo.py --wipe
```

Demo seed creates:
- Departments: `CSE`, `ECE`, `MEC`
- Labs (`09:00–16:00`): `cse-lab-1`, `ece-lab-1`
- Numeric PCs: `1851–1855` (CSE Lab 1), `1901–1905` (ECE Lab 1)
- 200 students (e.g., `20CSE012`, `21ECE001`, `23CSE003`) and 5 sample entries
- Staff logins (password `password123`): `itadmin`, `csehod`, `incharge1`, `eceincharge`

### 4. Run the server

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- Student form: `http://127.0.0.1:8000/`
- Staff portal: `http://127.0.0.1:8000/staff/login`

> **Tip:** Because submissions close at `16:00` IST per the PRD, testing after
> 4:00 PM shows the closed banner. Temporarily set `ENTRY_CLOSES_AT=23:59` in
> your local `.env` if you want to submit entries in the evening.

### 5. Verify tests & lint

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check .
```

Verified locally against PostgreSQL 16: **46 passed**, `ruff check .` clean,
and full Alembic round-trip (`upgrade head → downgrade base → upgrade head`)
passing.

---

## Environment Variables

Copy [`.env.example`](.env.example) (local) or
[`deploy/env.example`](deploy/env.example) (server) to `.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://...` | PostgreSQL 16 connection string |
| `ENVIRONMENT` | `development` | Set `production` on server (rejects placeholder `SECRET_KEY`) |
| `SECRET_KEY` | dev placeholder | Random secret signing staff session cookies |
| `ALLOWED_NETS` | `127.0.0.1/32,::1/128` | Comma-separated campus CIDRs allowed on all routes |
| `TRUSTED_PROXIES` | `127.0.0.1,::1` | Direct peers whose `X-Forwarded-For` is trusted |
| `LAB_DOMAIN` | `localhost` | Campus hostname (e.g., `labs.college.edu`) |
| `TIMEZONE` | `Asia/Kolkata` | Display & cutoff timezone |
| `MORNING_CUTOFF` | `12:35` | Before this: Slot 1 + Slot 2 pre-checked |
| `AFTERNOON_START` | `13:30` | From this until close: Slot 3 pre-checked |
| `ENTRY_CLOSES_AT` | `16:00` | Daily student submission cutoff |
| `PC_NUMBER_PATTERN` | `^[0-9]{1,6}$` | Regex for globally unique numeric PC numbers |
| `COOKIE_SECURE` | `false` / `true` | `true` on HTTPS server; `false` on local HTTP |
| `AUTOFILL_RATE` / `PC_LOOKUP_RATE` / `SUBMIT_RATE` | `20` / `30` / `10` | Per-cookie requests per minute |

---

## API Overview

| Group | Routes |
| --- | --- |
| **Student** (`ALLOWED_NETS`, no login) | `GET /`, `GET /api/context`, `GET /api/students/{register_number}`, `GET /api/systems/{system_number}`, `POST /api/entries`, `GET /healthz` |
| **Staff** (session + CSRF on writes) | `GET/POST /staff/login`, `POST /staff/logout`, `GET /api/staff/entries` (filter by `system_number`, `slot_id`, date, lab, dept, year, register no., status), `GET /api/staff/entries/export.csv`, `GET /api/staff/systems/{id}/history`, `PATCH /api/staff/entries/{id}` (`lab_incharge`/`it_admin`), `POST /api/staff/entries/{id}/cancel` (`lab_incharge`/`it_admin`), `GET /api/staff/live`, `GET /api/staff/conflicts`, `GET /api/staff/reports/summary` (`dimension=lab\|department\|year\|day\|slot`) |
| **Admin** (`it_admin` only + CSRF) | `GET/POST/PATCH /api/admin/students`, `POST /api/admin/students/import`, `GET/POST/PATCH /api/admin/labs`, `GET/POST/PATCH /api/admin/systems`, `POST /api/admin/systems/import`, `GET/POST/PATCH /api/admin/staff`, `GET /api/admin/departments`, `GET /api/admin/audit-log` |

All errors share one JSON format: `{"error": {"code": "...", "message": "..."}}`.

---

## CSV Import Formats

- **Students (`POST /api/admin/students/import`):**
  `register_number,name,department_code,year`
- **PC Systems (`POST /api/admin/systems/import`):**
  `system_number,lab_code,active` (`active` optional; `system_number` digits only)

---

## Campus Server Deployment (Linux)

1. Copy the repository to `/opt/labregister`, create `.venv`, install
   `requirements.txt`, copy `deploy/env.example` → `.env`, and set real values
   for `SECRET_KEY`, `ALLOWED_NETS`, `LAB_DOMAIN`, and `DATABASE_URL`.
2. Run `.venv/bin/alembic upgrade head`.
3. Install and enable the units under `deploy/systemd/`
   (`labregister.service`, `labregister-backup.service`,
   `labregister-backup.timer`) and make `deploy/backup-linux.sh` executable.
4. Run Caddy with [`deploy/Caddyfile`](deploy/Caddyfile) (`tls internal` or a
   college CA cert). If using `tls internal`, install Caddy's root certificate
   on lab PCs (Windows Group Policy; Linux OS trust store **and** Firefox's own
   certificate store).
5. Ask IT to point the captive portal post-login redirect (ideally scoped to
   lab PCs/subnets only) to `https://labs.<college-domain>/`.
6. Create the first IT admin account:
   ```bash
   .venv/bin/python scripts/create_admin.py --username itadmin --name "IT Admin"
   ```
   Then upload student and PC CSVs from `/staff/admin`.

---

## Security Notes

- **Campus-only:** Every route (including `/healthz`) returns `403` outside
  `ALLOWED_NETS`; `X-Forwarded-For` is trusted only from `TRUSTED_PROXIES`.
- **Auth & sessions:** Argon2id password hashes, signed `HttpOnly` `SameSite=Lax`
  session cookies, CSRF protection on every mutating staff/admin request, and
  placeholder `SECRET_KEY` rejection in `production`.
- **RBAC:** `hod` is strictly read-only (`403` on edits/cancels);
  `lab_incharge` edits are scoped to assigned labs (including when moving an
  entry to a different PC number).
- **Privacy & headers:** Autofill returns only name/department/year; PC check
  returns only PC number/lab name; CSP (`script-src 'self'`),
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`; Swagger/OpenAPI
  docs disabled; CSV rejection messages rendered via `textContent`.
