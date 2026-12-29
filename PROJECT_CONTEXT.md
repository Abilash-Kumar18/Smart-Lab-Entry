# Smart Lab Entry Register — Project Context & Handoff

Last updated: **2026-12-29**  
Source of truth PRD: [`PRD_Idea1.md`](PRD_Idea1.md) (**v1.3**) *(replaces the earlier AWS/PC-code design in `PRD Smart Lab Entry Register.md`)*

This file captures the complete context of the project, key design decisions, architecture, database schema, local environment state, verification results, and remaining next steps so any future session can resume immediately.

---

## 1. Key Design Decisions (Evolution Summary)

1. **Campus-only single server (no AWS):**
   - Runs inside the college LAN at one proposed fixed IP (`20.1.1.10`, DNS `labs.<college-domain>`).
   - Reachable only from campus subnets (`ALLOWED_NETS`); off-campus requests receive `403`.
2. **No PC codes, no startup scripts, no per-PC static IPs:**
   - The college captive portal (`http://20.1.1.1:8090/httpclient.html`) auto-opens on college Ethernet only and can redirect post-login to **one fixed URL**: `https://labs.<college-domain>/`.
   - Dropped `?s=PC_CODE`, `.bat`/`.desktop` startup scripts, `systems.token_hash`, `lr_pc`/`lr_lab` cookies, and student laptop mode.
3. **Globally unique numeric PC numbers (no lab dropdown):**
   - Every lab PC across the college has a unique numeric ID (e.g., `1851`, `1852`, `1853`).
   - Students type only **register number** + **PC number**; the server validates the PC against active rows in `systems` and automatically derives `lab_id`.
4. **Three fixed period slot checkboxes (no custom time override in MVP):**
   - `slot_1`: `09:00 – 10:40` (first two periods before break)
   - `slot_2`: `10:55 – 12:30` (two periods after break, before lunch)
   - `slot_3`: `13:30 – 16:00` (three periods after lunch)
   - **Auto-defaults & daily cutoff (`Asia/Kolkata`):**
     - `< 12:35` → `["slot_1", "slot_2"]` pre-checked, accepting entries
     - `12:35 – 13:29` (lunch window) → `[]` pre-checked, accepting entries (student picks)
     - `13:30 – 15:59` → `["slot_3"]` pre-checked, accepting entries
     - `≥ 16:00` → `[]`, **closed** (`422 lab_closed` on `POST /api/entries`; staff edits/cancels stay open)
   - Saved as **one `entries` row per checked slot inside a single atomic DB transaction** (breaks and lunch are never counted as lab hours; any overlap rolls back the entire submit with `409 overlap`).
5. **RBAC:**
   - **`lab_incharge`:** assigned labs only (`staff_labs`); can view, search, export CSV, view live & conflicts, and **edit times and/or PC number** or cancel entries (required reason → `audit_log`). Moving a PC across labs checks visibility on **both** old and new labs.
   - **`hod`:** department labs (`departments.id`); **strictly read-only** (`403` on edit/cancel). Can view, search, export CSV, and view summary reports.
   - **`it_admin`:** all labs; full access plus student CSV import, **PC CSV import**, lab/system/staff CRUD, departments list, and audit log.
6. **CSV Imports:**
   - Students: `POST /api/admin/students/import` (`register_number,name,department_code,year`)
   - PCs: `POST /api/admin/systems/import` (`system_number,lab_code[,active]`)
   - Bulk paper-fallback entry import is out of scope for MVP.

---

## 2. Architecture & Request Flow

```text
Lab PCs (college Ethernet, DHCP, no scripts/cookies needed)
   │  plug in cable -> captive portal login
   ▼
College Captive Portal  20.1.1.1:8090
   │  post-login redirect to ONE fixed URL
   ▼
Campus Server (Linux)   20.1.1.10 (labs.<college-domain>)
   ├── Caddy            HTTPS (:443, `tls internal` or college CA), ALLOWED_NETS check
   ├── FastAPI/Uvicorn  localhost :8000 (2 workers), HTML + JSON API
   ├── PostgreSQL 16    localhost :5432 (btree_gist exclusion constraint)
   └── Backup timer     nightly pg_dump via deploy/backup-linux.sh (keep 14 days)
```

- **Security:** `AllowListMiddleware` gates all routes (including `/healthz`), trusts `X-Forwarded-For` only from `TRUSTED_PROXIES`; `SecurityHeadersMiddleware` sets CSP (`script-src 'self'`), `nosniff`, `X-Frame-Options: DENY`; Swagger/OpenAPI docs disabled; Argon2id passwords; signed `HttpOnly` `SameSite=Lax` sessions; CSRF on all mutating staff/admin endpoints; `extra="forbid"` on request models; `production` refuses placeholder `SECRET_KEY`; per-cookie rate limiting (`lr_did`) because lab PCs may share one IP/NAT.
- **Conflict/overlap handling:** GiST exclusion constraint on `entries` (`register_number WITH =, tstzrange(starts_at, ends_at) WITH && WHERE status = 'active'`). Both `23P01` (exclusion violation) and `40P01` (concurrent deadlock) map to `409 overlap`. Two different students on the same PC in overlapping slots are allowed and surface in `/staff/conflicts` (with human-readable `system_number` and `lab_name`).

---

## 3. Codebase Map

| Area | Key Files |
| --- | --- |
| Core app | `app/main.py`, `app/config.py`, `app/db.py`, `app/deps.py`, `app/errors.py`, `app/middleware.py`, `app/security.py`, `app/timeutil.py`, `app/templating.py` |
| Models & schemas | `app/models.py` (10 tables), `app/schemas.py` (`EntryCreate`, `EntryUpdate`, `SystemIn/Update`, etc.) |
| Routers | `app/routers/health.py`, `student.py`, `staff.py`, `admin.py` |
| Services | `app/services/audit.py`, `entries.py`, `reports.py`, `students.py`, `systems.py` |
| Templates | `app/templates/base.html`, `base_staff.html`, `student_entry.html`, `staff_login.html`, `staff_entries.html`, `staff_live.html`, `staff_conflicts.html`, `staff_summary.html`, `admin.html` |
| Static assets | `app/static/css/app.css`, `app/static/js/app.js`, `app/static/js/staff.js`, `app/static/js/htmx.min.js` |
| Migrations | `migrations/versions/0001_initial_schema.py`, `0002_slots_and_unique_pc.py` (reversible) |
| Scripts | `scripts/create_admin.py`, `scripts/seed_demo.py` |
| Deploy | `deploy/Caddyfile` (`tls internal`), `deploy/env.example`, `deploy/backup-linux.sh`, `deploy/systemd/{labregister.service, labregister-backup.service, labregister-backup.timer}`, plus existing Windows scripts (`install-services.ps1`, `backup.ps1`). Obsolete `startup-*.tmpl` files were removed. |
| Tests | `tests/conftest.py`, `test_access_control.py`, `test_student_flow.py`, `test_staff.py`, `test_reports.py`, `test_admin.py` |

### Key DB Schema Updates (Migration `0002_slots_and_unique_pc`)
- Added `time_slots` table seeded with `slot_1`, `slot_2`, `slot_3`.
- `systems`: dropped `token_hash` and `systems_lab_number_key`; added global `UNIQUE (system_number)` and `CHECK (system_number ~ '^[0-9]{1,6}$')`.
- `entries`: added `slot_id` (nullable FK → `time_slots.id`) + `entries_slot_time_idx`; set `system_id NOT NULL`.

---

## 4. Notable Fixes Already Included in the Rebuild

- Enforced **HOD read-only** (`403`) on `PATCH /api/staff/entries/{id}` and `POST /api/staff/entries/{id}/cancel`, and hid Edit/Cancel buttons in UI.
- Enabled staff edits to change **`system_number`** (updates `lab_id`, checks visibility on both labs, clears `slot_id` when times change to custom, logs full `from`/`to` diff in `audit_log`).
- Fixed XSS risk in `app/static/js/staff.js` (CSV rejection rows now rendered via `textContent` / DOM nodes instead of `innerHTML`).
- Fixed naive datetime comparison in `admin.py` `audit_log` date filter (now uses `timeutil.day_bounds()` in `Asia/Kolkata`).
- Added `tzdata>=2024.1` to `requirements.txt` (needed on Windows for `ZoneInfo("Asia/Kolkata")`).
- Updated `tests/conftest.py` to reset the `public` schema instead of dropping/recreating `labregister_test` (so `labregister` DB user doesn't need `CREATEDB`).
- Added `GET /api/systems/{system_number}` (rate-limited, returns only `system_number` + `lab_name`), `system_number`/`slot_id` filters on staff entries, `slot` summary dimension, and `POST /api/admin/systems/import`.
- Updated `.gitignore` (ignores `.env*`, `.venv/`, caches, `*.dump`, `entries-*.csv`, `*.key`/`*.pem`/`*.crt`, `.vscode/`, OS files) and `README.md`.

---

## 5. Local Environment State (This Machine)

- **Virtualenv:** `.venv` using **CPython 3.12.13** (via `uv`; global Python is 3.14.3, so select `.venv\Scripts\python.exe` in the IDE).
- **Packages installed in `.venv`:** all packages in `requirements.txt` (`tzdata` included) + `pytest`, `httpx`, `ruff`.
- **PostgreSQL 16:** Installed manually via official Windows installer on `127.0.0.1:5432`.
  - Role: `labregister` (dev password in `.env` — local only)
  - Databases: `labregister` (migrated to head + seeded) and `labregister_test` (used by `pytest`)
- **`.env`:** Exists locally (copied from `.env.example`, gitignored).
- **Demo seed currently in `labregister`:**
  - Labs (`09:00–16:00`): `cse-lab-1`, `ece-lab-1`
  - PCs: `1851–1855` (CSE Lab 1), `1901–1905` (ECE Lab 1)
  - Sample students without entries yet: `20CSE012`, `20CSE024`, `20CSE036`
  - Sample students already in `slot_1`: `21ECE001` (PC `1851`), `23CSE003` (PC `1853`)
  - Demo staff usernames (dev password `password123`): `itadmin`, `csehod`, `incharge1`, `eceincharge`

---

## 6. Verification Status (All Green ✅)

- `alembic upgrade head` (`0001_initial → 0002_slots_and_unique_pc`) → exit `0`
- `alembic downgrade base` → exit `0`
- `alembic upgrade head` → exit `0`
- `scripts\seed_demo.py --wipe` → exit `0`
- `pytest -v` → **46 passed in 14.56s**
  - `test_access_control.py` (11), `test_admin.py` (7), `test_reports.py` (4), `test_staff.py` (9), `test_student_flow.py` (15)
- `ruff check .` → **All checks passed!**
- `node --check app/static/js/app.js` & `staff.js` → exit `0`
- Static cross-check: 23 `app` modules, 71 HTML IDs, `IMPORT_ERRORS: NONE`, `MISSING_DOM_IDS: NONE`, 0 stale v1 references.

---

## 7. Quick Commands

```powershell
# Run dev server
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Run tests & lint
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check .

# Reset demo data
.\.venv\Scripts\python.exe scripts\seed_demo.py --wipe
```

> Testing tip: Because submissions close at `16:00` IST, temporarily set `ENTRY_CLOSES_AT=23:59` in local `.env` when testing student submits in the evening.

---

## 8. Open Items / Next Steps

1. **Git:** Changes are currently uncommitted in the working tree (ready to review/commit/push to `origin/main`).
2. **College IT confirmations (from `PRD_Idea1.md` Section 11–12):**
   - Exact campus/lab subnets (`ALLOWED_NETS`) and confirmation that `20.1.1.x` is strictly internal.
   - One static IP (`20.1.1.10`) + internal DNS name (`labs.<college-domain>`).
   - Whether captive portal post-login redirect can be scoped to **lab PCs/subnets only** (not hostel/library/staff phones).
   - Internal HTTPS root CA rollout (Windows Group Policy; Linux OS trust store **and** Firefox cert store).
   - Complete CSV of numeric PC numbers (`system_number,lab_code`) and exact digit range (currently `^[0-9]{1,6}$`).
   - Confirm lunch-window default (`12:35–13:29` leaving checkboxes unchecked), pilot lab, retention period, and server maintainer.
3. **Demo replica (Phase 4):** VirtualBox `labnet` with portal stand-in on `20.1.1.1:8090`, entry server on `20.1.1.10`, and test lab PC VMs.
