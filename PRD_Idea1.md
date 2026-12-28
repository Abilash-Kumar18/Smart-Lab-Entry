# PRD: Smart Lab Entry Register (Idea 1, Campus Server)

Version 1.3 · Dec 29, 2026 · @AK  
Status: draft for principal and IT approval

> **Changes in v1.3:** Fixed all review findings from v1.2 — HOD is explicitly **read-only**, student submissions close at **`16:00`**, staff edits support changing **PC number** (plus times), added **`POST /api/admin/systems/import`** (PC CSV import), added `entries.system_id NOT NULL` and `entries.slot_id`, resolved `labs` hours vs `time_slots`, aligned Section 6 & 7.8, corrected capacity math and `audit_log` wording, added a dedicated **Tech Stack** section, and updated **Architecture**, **Code Structure**, and **Delivery Plan** to match the existing repository.

---

## 1. Purpose

Lab visits are recorded in a handwritten register. Each entry takes eight fields, entries get missed, and records are hard to search. This system replaces the paper register with a simple web form hosted on a server inside the college network, served at **one fixed URL** for every lab PC.

When a PC connects to the college Ethernet, the existing captive portal opens for network login and redirects to the fixed entry form URL. Students enter only their **register number** and **PC number**, verify the pre-selected **time slot(s)**, and submit.

This document covers the MVP (for principal and IT approval) and the architecture needed to scale college-wide.

---

## 2. Scope

### In scope (MVP)

- Single fixed entry form URL accessible on the college network only
- Captive portal post-login redirect to the fixed URL (college Ethernet only; never opens on public/home networks)
- Student details autofilled from the student list by register number
- Globally unique numeric PC number input (e.g., `1851`, `1852`, `1853`), validated against the registered systems table — server automatically resolves the lab (no lab dropdown needed)
- Three fixed period slot checkboxes with automatic time-based default selection (before lunch vs after lunch), open until `16:00`
- Staff login with three roles: **lab in-charge** (assigned labs, edit/cancel), **HOD** (department labs, **read-only**), **IT admin** (all labs, full admin)
- Entry search (including by PC number), CSV export, and audited edit (times or PC number) / cancel
- CSV imports for **students** and **PC systems**
- Nightly database backup on the campus server

### Already built in prototype (included as bonus)

- Live view of who is in each lab now (`/staff/live`, `/api/staff/live`)
- Conflicts list for lab in-charge review (`/staff/conflicts`, `/api/staff/conflicts`)
- Summary reports by lab, department, year, and day (`/staff/summary`, `/api/staff/reports/summary`)

### Out of scope

- Per-PC startup scripts (`.bat` / `.desktop`), private PC codes (`?s=PC_CODE`), and per-PC cookies
- Per-PC static IP / DHCP reservation requirements
- Lab selection dropdown on the student form
- Custom/free-form in-time and out-time override (can be added later if needed)
- Student submissions after `16:00`
- Bulk CSV import of paper-fallback entries (handled manually in MVP if an outage occurs; can be added later)
- Student laptops and personal devices
- Access from outside campus / cloud hosting
- ID card, RFID or biometric check-in
- Student passwords or single sign-on
- Automatic out time from PC logout
- Integration with attendance, timetable or grading systems

---

## 3. Goals and success metrics

| Metric | Target | How it is measured |
| --- | --- | --- |
| Time to submit an entry | Under 10–15 seconds | Stopwatch test with 10 students in the pilot lab |
| Entries with all fields filled | 100% | Enforced by the form and database constraints |
| Lab visits captured | At least 95% | In-charge compares a day's entries with headcount |
| Time to find who used a PC on a date | Under 1 minute | Search by PC number and date |
| Pilot duration | 2 weeks, one lab | Pilot log |
| Labs live | All CSE labs after pilot, then college-wide | Rollout plan |

---

## 4. Users and roles

| Role | Who | Permissions & Needs |
| --- | --- | --- |
| Student | Anyone using a college lab PC | No login; submit an entry using register number, PC number, and slot checkboxes (until `16:00`) |
| Lab in-charge | Staff on duty in a lab | Assigned labs only; view, search, export CSV, live view, conflicts, edit (times/PC) & cancel with required reason |
| HOD or department admin | Reviews lab usage | **Read-only** for labs in their department; view, search, export CSV, summary reports (cannot edit, cancel, or administer) |
| College IT admin | Runs the server | All labs; everything above plus student/PC CSV imports, lab/PC/staff management, audit log, backups |

---

## 5. User flow

1. The student connects/logs in on a lab PC on the college Ethernet.
2. The existing college captive portal (`http://20.1.1.1:8090/httpclient.html`) opens automatically for network login. *(Happens only on college Ethernet, never on public/home networks.)*
3. After portal login, the browser is redirected to the **single fixed URL**: `https://labs.<college-domain>/`.
4. The server checks the current time (`Asia/Kolkata`) and sets the form state:

   | Current server time | Default checkboxes | Submit allowed? |
   | --- | --- | --- |
   | Before `12:35` | Slot 1 + Slot 2 checked | Yes |
   | `12:35` – `13:29` (lunch) | None pre-checked | Yes (student chooses) |
   | `13:30` – `15:59` | Slot 3 checked | Yes |
   | `16:00` onward | None (form shows closed message) | **No** (`422 lab_closed`) |

5. The student types their **register number** → name, department, and year autofill automatically.
6. The student enters their **PC number** (e.g., `1852`) → server validates that it exists and is active, and derives the lab automatically.
7. The student keeps or adjusts the **slot checkboxes** (at least one must be selected) and clicks **Submit**.
8. The server saves **one entry row per selected slot** inside a single atomic database transaction.
9. Confirmation shows the saved entry summary (with generated serial number(s)) for **10 seconds**, then the form resets for the next student.

An invalid/inactive register number, unknown/inactive PC number, missing or duplicate slot, submission after `16:00`, or overlapping slot shows a plain-language error and keeps the student on the form.

---

## 6. Functional requirements

### Must have (MVP)

- **FR-1 Entry form.** One page at the fixed URL `/` with three controls: **register number** (text), **PC number** (numeric format, e.g., `1852`), and **time slots** (three checkboxes). No lab dropdown and no PC code in the URL.
- **FR-2 Autofill.** Name, department, and year appear after the register number is entered. An unknown or inactive register number blocks submit.
- **FR-3 PC number validation and lab resolution.** Every PC across the college has a **globally unique numeric PC number** (e.g., `1851`, `1852`, `1853`). Input is restricted to digits only and checked against active rows in `systems`. Unknown or inactive numbers are rejected with a clear error. The server automatically resolves `lab_id` from the matched system — students never pick a lab.
- **FR-4 Fixed period slots with smart defaults.** Students select one or more checkboxes from the three college lab slots (no custom time input in MVP):
  - **Slot 1:** `09:00 – 10:40` (first two periods before break)
  - **Slot 2:** `10:55 – 12:30` (two periods after break, before lunch)
  - **Slot 3:** `13:30 – 16:00` (three periods after lunch)
  - Default selection follows the table in Section 5 (`Asia/Kolkata`). Duplicate slot codes in a request are rejected (`422`), and at least one slot is required.
- **FR-5 Closing cutoff (`16:00`).** Student submissions are accepted only before `16:00` (`ENTRY_CLOSES_AT`, configurable via `.env`). At `16:00` and later, the form displays a clear "Lab entry is closed for today (after 16:00)" notice and `POST /api/entries` returns `422` (`lab_closed`). Staff edits/cancellations remain available anytime.
- **FR-6 Per-slot storage and accurate hours.** Each checked slot is saved as its own row in `entries` within **one atomic database transaction** (all-or-nothing). The 15-minute morning break (`10:40–10:55`) and 1-hour lunch (`12:30–13:30`) are never counted as lab hours, and non-adjacent selections (e.g., Slot 1 + Slot 3) work cleanly. Each slot row links to its `slot_id` in `time_slots`.
- **FR-7 Serial number.** The system generates the `Sno` (`entries.id`) for each saved entry row.
- **FR-8 Overlap check.** One student cannot hold overlapping active slots — blocked at the database level (`409 Conflict`) and rolled back atomically if any selected slot conflicts. Two different students choosing the same PC number in the same slot are allowed to save and raise a warning for the lab in-charge (not a block), helping catch mistyped PC numbers.
- **FR-9 Confirmation.** Saved entry details (`Sno`, student, lab, PC number, slot times) are displayed for 10 seconds, then the form resets.
- **FR-10 Network-only access.** Requests from outside the configured campus subnets (`ALLOWED_NETS`) receive `403`.
- **FR-11 Staff login & RBAC.** Separate permissions for `lab_incharge` (assigned labs), `hod` (**read-only**, department labs), and `it_admin` (all labs + admin).
- **FR-12 Search and filter.** Filter by date, lab, **PC number (`system_number`)**, department, year, and register number, including "who used PC 1852 before".
- **FR-13 CSV export.** Any filtered view exports to CSV (scoped to the staff member's visible labs).
- **FR-14 Edit and cancel.** **Lab in-charge and IT admin only** (`HOD` is read-only and receives `403`) can edit an entry's **times** and/or **PC number (`system_number`)**, or cancel an entry, with a required reason saved to `audit_log`. Changing PC number automatically updates `lab_id` — a lab in-charge may only move an entry between labs they are assigned to.
- **FR-15 Student import.** IT admin uploads a CSV of `register_number, name, department_code, year`. Adds/updates valid rows and reports rejected rows with line numbers and reasons.
- **FR-16 Lab and PC management (including PC CSV import).** IT admin manages labs and globally unique numeric PC numbers (`1851`, `1852`, `1853`), either individually or via CSV upload (`system_number, lab_code`, optional `active`). Rejected rows are reported with reasons.

### Built-in bonus features (already in prototype)

- Live view of who is in each lab now (`lab_incharge`, `it_admin`)
- Conflicts list for lab in-charge review (`lab_incharge`, `it_admin`)
- Summary reports by lab, department, year, and day (`hod`, `it_admin`)

### Could have (later)

- Optional custom time override for late/special sessions
- CSV import for paper-fallback entries after an outage
- Student history view by register number
- Barcode scanner input
- HOD dashboard across all labs
- Automatic lab/PC cross-check via subnet or IP-to-MAC mapping as a warning (not a block)

---

## 7. Architecture, Tech Stack & Code Structure

### 7.1 High-level architecture

```text
Lab PCs (college Ethernet, any lab switch, DHCP IP)
   │  no startup script, no PC code, no PC cookie, no static PC IP
   ▼
College captive portal     20.1.1.1:8090          (existing, managed by IT)
   │  after login, redirects to ONE fixed URL
   ▼
Campus server              20.1.1.10 (fixed, IT-assigned, Linux)
   ├── Caddy               HTTPS (:443), reverse proxy, subnet check (ALLOWED_NETS)
   ├── FastAPI app         Uvicorn, 2 workers, HTML + JSON API (localhost :8000)
   ├── PostgreSQL 16       localhost :5432 only (btree_gist exclusion lock)
   └── Backup job          nightly pg_dump to backup disk, weekly off-server copy
```

One campus server handles both the MVP and the entire college. No Redis, message queue, client agents, or per-PC credentials are required.

### 7.2 Tech stack

| Layer | Technology | Why |
| --- | --- | --- |
| Backend API & pages | Python 3.12+, **FastAPI** `0.115`, **Uvicorn** (2 workers) | Fast, minimal, typed validation, single process |
| Frontend | **Jinja2** templates, vanilla JS (`app.js`, `staff.js`), bundled **HTMX** | Zero build step, works offline on campus LAN, CSP-safe (no inline scripts) |
| Database | **PostgreSQL 16** (`btree_gist` extension) | Hard database-level overlap exclusion constraint + GiST conflict index |
| ORM & migrations | **SQLAlchemy 2.0**, **Alembic**, `psycopg` v3 | Explicit schema versioning (`upgrade` / `downgrade`) |
| Validation & config | **Pydantic v2** (`extra="forbid"`), **pydantic-settings** | Strict payload validation and `.env`-driven host config |
| Security | **Argon2id** (`argon2-cffi`), **itsdangerous** signed cookies, CSRF tokens | Strong password hashing and stateless signed sessions |
| Reverse proxy & TLS | **Caddy** (`tls internal` or college internal CA) | Automatic HTTPS, gzip, clean subnet gating in front of Uvicorn |
| Server OS & services | Linux (preferred) with **systemd** units *(Windows/NSSM scripts also exist in repo)* | Free, lightweight, easy cron/timer backups |
| Testing & lint | **pytest** (against real PostgreSQL 16), **ruff** | Exercises real GiST constraints, deadlocks, RBAC, and CSV imports |

### 7.3 Network addressing

| Item | Value | Notes |
| --- | --- | --- |
| Campus range | `20.1.1.0/24` (to confirm) | IT confirms subnet mask and **all** lab VLANs/subnets |
| Gateway | Assigned by IT | Used for routing between lab PCs, portal, and server |
| Portal | `20.1.1.1:8090` | Existing; IT adds post-login redirect to the fixed entry URL |
| Entry server | `20.1.1.10` (proposed) | One static IP outside the DHCP pool, assigned by IT |
| Lab PCs | Normal DHCP | **No fixed IPs or reservations needed** |
| DNS name | `labs.<college-domain>` | Points to `20.1.1.10` (`hosts` file used for local demo) |
| `ALLOWED_NETS` | Campus subnets (to confirm) | Only these addresses can reach any route (including `/healthz`) |

**Address range note.** `20.x.x.x` is a publicly routable block on the internet. Because the portal already uses `20.1.1.1`, IT should confirm that `20.1.1.x` is strictly reserved for internal campus use with no conflict against external websites. If IT uses a private range (`10.x` or `192.168.x`), the design is unchanged — only `ALLOWED_NETS` and the server IP change.

**Why this works only on college Ethernet:** On home Wi-Fi or a mobile hotspot, neither the portal (`20.1.1.1`) nor `labs.<college-domain>` exists, so the form never auto-opens and cannot be reached externally.

### 7.4 Network and security

- Open ports on server: **443 (HTTPS)** from campus subnets only, and **22 (SSH)** from the IT admin machine only.
- PostgreSQL and FastAPI listen on **localhost only** — reachable only through Caddy.
- HTTPS certificate: college internal CA, or Caddy's internal CA with its root certificate installed on lab PCs. **Note for Linux + Firefox:** Firefox uses its own certificate store separate from the OS trust store, so IT must install the root CA there as well (or via Firefox policy `policies.json`) to avoid warnings.
- Both Caddy and FastAPI enforce `ALLOWED_NETS` and return `403` to any other address.
- `X-Forwarded-For` is trusted only when the direct TCP peer is Caddy on `127.0.0.1` / `::1`.
- CSP headers (`script-src 'self'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`. Swagger/OpenAPI docs disabled in production.
- Staff passwords hashed with **Argon2id**; `SECRET_KEY` placeholder check blocks unsafe production startup; CSRF tokens guard every mutating staff/admin request.
- Per-device rate limiting uses a browser cookie (`lr_did`) rather than client IP (since lab PCs may share a NAT/gateway IP). *Note: cookie resets on Deep Freeze/incognito, so rate limiting is best-effort spam/typo protection on the trusted LAN.*
- Layer-2 switches carry traffic transparently and require no special configuration.

### 7.5 PC identification & captive portal redirect

1. **Setup:** IT registers each PC's unique sticker number (e.g., `1851`, `1852`, `1853`) and its lab in `systems` (via UI or CSV import). `system_number` is **globally unique**.
2. **Launch:** Captive portal (`20.1.1.1:8090`) redirects post-login to the single fixed URL `https://labs.<college-domain>/`. *(IT to confirm redirect can be scoped to lab PCs/subnets only so hostel/library/staff phones aren't redirected.)*
3. **Validation & resolution:** Student types the numeric PC number. Server validates digits-only format and queries `systems WHERE system_number = :num AND active = true`. Not found/inactive → `422`. Found → `system_id` and `lab_id` resolve automatically.
4. **Error detection:** Two different students entering the same PC number in overlapping slots both save and surface in `/staff/conflicts`, helping catch mistyped PC numbers.

This survives **Deep Freeze**, wiped browser profiles, incognito mode, DHCP IP changes, and multiple switches with **zero software installed on lab PCs**.

### 7.6 Code structure (mapped to the existing repo)

```text
Smart-Lab-Entry/
  app/
    main.py                FastAPI app factory, middleware, routers
    config.py              .env settings (add: ENTRY_CLOSES_AT, LUNCH_START, LUNCH_END, PC_NUMBER_PATTERN)
    db.py                  SQLAlchemy engine & session dependency
    deps.py                auth, RBAC (enforce HOD read-only), CSRF, lab scope (remove pc_cookie logic)
    errors.py              uniform {"error": {"code", "message"}} handlers
    middleware.py          AllowListMiddleware + SecurityHeadersMiddleware
    models.py              SQLAlchemy models (add TimeSlot; Entry.slot_id; Entry.system_id NOT NULL)
    schemas.py             Pydantic v2 request/response models (extra="forbid"; slot list + PC number)
    security.py            Argon2id, signed sessions, CSRF, allow-list, RateLimiter
    templating.py          Jinja2 setup
    timeutil.py            Asia/Kolkata helpers, slot default & closing-cutoff logic
    routers/
      health.py            GET /healthz
      student.py           GET /, /api/context, /api/students/{reg}, /api/systems/{num}, POST /api/entries
      staff.py             login/logout, entries, export, system_number filter, live, conflicts, edit/cancel, reports
      admin.py             students (+import), labs, systems (+import), staff, departments, audit-log
    services/
      audit.py             audit_log helper
      entries.py           atomic multi-slot create, cutoff check, conflict/deadlock -> 409, query filters
      reports.py           summary (by lab/dept/year/day/slot), live_now, conflicts
      students.py          autofill lookup + CSV import
      systems.py           PC lookup, CRUD + CSV import (replaces token/startup-script helpers)
    templates/             base.html, base_staff.html, student_entry.html,
                           staff_login.html, staff_entries.html, staff_live.html,
                           staff_conflicts.html, staff_summary.html, admin.html
    static/
      css/app.css
      js/app.js            autofill, PC validation check, slot checkboxes, 10s confirmation reset
      js/staff.js          staff filters, edit time/PC, cancel, admin imports (escape CSV errors!)
      js/htmx.min.js
  migrations/
    versions/
      0001_initial_schema.py             existing baseline schema
      0002_slots_and_unique_pc.py        [planned] time_slots, global UNIQUE system_number,
                                         drop token_hash, Entry.slot_id, Entry.system_id NOT NULL
  deploy/
    Caddyfile                            update for internal CA (`tls internal` or college cert)
    systemd/                             [planned] labregister.service, backup.service, backup.timer
    backup-linux.sh                      [planned] nightly pg_dump + retention + weekly off-server copy
    install-services.ps1, backup.ps1     existing Windows Server scripts (kept as alternative)
  scripts/
    create_admin.py        create/reset IT admin
    seed_demo.py           seed depts, labs, numeric PCs (1851+), time_slots, students, demo entries
  tests/
    conftest.py            real PostgreSQL 16 test fixture
    test_access_control.py, test_student_flow.py, test_staff.py, test_reports.py, test_admin.py
  requirements.txt, pyproject.toml, .env.example, README.md
```

### 7.7 Database schema (PostgreSQL 16 — 10 tables)

| Table | Purpose |
| --- | --- |
| `departments` | Department codes and names |
| `students` | Register number (PK), name, department, year, active flag |
| `labs` | Lab code, name, department, `opens_at`, `closes_at`, active flag |
| `systems` | **Globally `UNIQUE` `system_number`** (numeric format, e.g., `1852`), `lab_id`, active flag *(no `token_hash`)* |
| `time_slots` | Seeded fixed slots: `slot_1` (`09:00–10:40`), `slot_2` (`10:55–12:30`), `slot_3` (`13:30–16:00`), `label`, `sort_order`, `active` |
| `staff_users` | Staff accounts, role (`lab_incharge`, `hod`, `it_admin`), `department_id`, Argon2id `password_hash`, `active` |
| `staff_labs` | Maps `lab_incharge` accounts to assigned labs |
| `entries` | One row per student visit **slot**: student snapshot, `lab_id`, **`system_id NOT NULL`**, **`slot_id` (nullable FK → `time_slots.id`)**, `starts_at`/`ends_at` (`timestamptz`), `status` (`active` / `cancelled`) |
| `audit_log` | Every edit, cancel, login, import, and admin change (`reason` **required** for edit/cancel; optional/null for login and admin actions) |
| `student_imports` | History of student CSV imports and row counts *(can reuse or add `system_imports` count in `audit_log`)* |

**Key rules & constraints:**

- **`labs.opens_at` / `closes_at` vs `time_slots`:** `time_slots` defines the three selectable student slots (`09:00–16:00`). `labs.opens_at`/`closes_at` is kept for reference and validation — when a student submits a slot, the slot must fit within that lab's configured hours (`slot.starts_at >= lab.opens_at AND slot.ends_at <= lab.closes_at`), so standard labs are seeded with `09:00–16:00` (or wider if needed for staff).
- **`entries.system_id` is `NOT NULL`** (personal laptops are out of scope).
- **`entries.slot_id`** records which fixed slot was chosen (nullable so staff edits to custom times remain valid).
- **`systems.system_number`** is globally `UNIQUE` with a numeric check constraint (`^[0-9]{1,6}$` — exact digit rule confirmed with IT).
- **Non-overlap exclusion constraint** (`btree_gist`) blocks overlapping active entries for the same `register_number`; deadlocks (`40P01`) and exclusion violations (`23P01`) both map to `409 Conflict`.
- **Snapshot fields** (`student_name`, `department_id`, `student_year`) keep historical records accurate after student promotion.
- **Soft cancel:** Cancel sets `status = 'cancelled'`; rows are never deleted.
- **Indexes:** `(lab_id, starts_at DESC)`, `(system_id, starts_at DESC)`, `(register_number, starts_at DESC)`, `(department_id, starts_at DESC)`, GiST `(system_id, tstzrange(starts_at, ends_at)) WHERE status = 'active'`, plus `audit_log` indexes.

### 7.8 API contract

**Student routes (campus network, no login):**

| Method | Path | Behavior |
| --- | --- | --- |
| `GET` | `/` | Fixed entry form URL |
| `GET` | `/api/context` | Server time (`Asia/Kolkata`), `accepting_entries` (`true` before `16:00`, `false` at/after `16:00`), `closes_at` (`"16:00"`), active `time_slots`, and `default_slots` (`< 12:35` → `["slot_1","slot_2"]`; `12:35–13:29` → `[]`; `13:30–15:59` → `["slot_3"]`; `>= 16:00` → `[]`) |
| `GET` | `/api/students/{register_number}` | Autofill — returns `register_number`, `name`, `department`, `year` only (**rate-limited per cookie**) |
| `GET` | `/api/systems/{system_number}` | Optional instant PC check — returns `system_number`, `lab_name` only (**rate-limited per cookie**; `404`/`422` if invalid/inactive) |
| `POST` | `/api/entries` | Accepts `{register_number, system_number, slots: ["slot_1", ...]}`. Rejects after `16:00` (`422 lab_closed`), duplicate/empty slots (`422`), unknown/inactive student (`404`) or PC (`422`), or overlap (`409`, full rollback). Returns **`201 Created`** with `{"entries": [...]}` (one item per slot, each with its generated `id` / `Sno`). |
| `GET` | `/healthz` | Health check (`ALLOWED_NETS`-gated) |

**Staff routes (login required; CSRF on mutating calls):**

| Method | Path | Roles | Behavior |
| --- | --- | --- | --- |
| `GET/POST` | `/staff/login`, `POST /staff/logout` | All staff | Signed session cookie + `lr_csrf` |
| `GET` | `/staff/entries`, `/api/staff/entries` | All staff (scoped) | Filters: `date_from`, `date_to`, `lab_id`, `system_id`, **`system_number`**, `department_id`, `year`, `register_number`, `status`, **`slot_id`** |
| `GET` | `/api/staff/entries/export.csv` | All staff (scoped) | CSV download matching current filters |
| `GET` | `/api/staff/systems/{id}/history` | All staff (scoped) | Usage history for one PC |
| `PATCH` | `/api/staff/entries/{id}` | **`lab_incharge`, `it_admin`** (`hod` → `403`) | Edit `in_time`/`out_time` and/or **`system_number`** (auto-updates `lab_id`; checks scope on both old & new labs). Requires `reason`. Writes full before/after diff to `audit_log`. |
| `POST` | `/api/staff/entries/{id}/cancel` | **`lab_incharge`, `it_admin`** (`hod` → `403`) | Cancel entry with required `reason`. Audited. |
| `GET` | `/api/staff/live` *(bonus, built)* | `lab_incharge`, `it_admin` | Entries active right now, grouped by lab |
| `GET` | `/api/staff/conflicts` *(bonus, built)* | `lab_incharge`, `it_admin` | Two different students on the same PC in overlapping slots |
| `GET` | `/api/staff/reports/summary` *(bonus, built)* | `hod`, `it_admin` | Counts + hours grouped by `lab`, `department`, `year`, `day`, or `slot` |

**Admin routes (`it_admin` only; CSRF on mutating calls):**

- `GET/POST/PATCH /api/admin/students`, `POST /api/admin/students/import` (`register_number, name, department_code, year`)
- `GET/POST/PATCH /api/admin/labs`
- `GET/POST/PATCH /api/admin/systems`, **`POST /api/admin/systems/import`** (`system_number, lab_code`, optional `active`; reports added/updated/rejected rows)
- `GET/POST/PATCH /api/admin/staff`
- `GET /api/admin/departments`
- `GET /api/admin/audit-log` (using timezone-aware `Asia/Kolkata` date bounds)

All errors use one format: `{"error": {"code": "...", "message": "..."}}`.

---

## 8. Non-functional requirements

| Area | Requirement |
| --- | --- |
| Performance | Form loads in under 2 seconds on campus LAN; a full lab submitting within minutes causes zero 5xx errors |
| Availability | Up during lab hours (`09:00–16:00`); paper fallback register if server is down (staff enter/adjust records afterwards; bulk entry CSV import is post-MVP) |
| Capacity (MVP) | One lab, ~60–120 slot rows/day (~12k–24k rows over ~200 working days/year) |
| Capacity (college-wide) | ~20 labs, ~1,200–2,400 slot rows/day (buffered to **1,500–3,000/day** ≈ **300k–600k rows per ~200-working-day academic year**); one server handles this comfortably |
| Backups | Nightly `pg_dump` kept 14 days on backup disk, weekly off-server copy, restore tested once per term |
| Security | Campus-only access, HTTPS, Argon2id passwords, RBAC (HOD read-only), CSRF protection, strict validation (`extra="forbid"`), per-cookie rate limits, HTML-escaped UI rendering |
| Privacy | Store only required register fields; autofill exposes only name/dept/year; PC check exposes only number/lab name; DPDP notice shown on form |
| Retention | Keep entries for one academic year, then archive (college to confirm) |
| Maintainability | Free open-source stack; zero client software on lab PCs |

---

## 9. Scaling to the whole college

| Growth step | What changes |
| --- | --- |
| Add labs and PCs | Register new lab and upload/add unique PC numbers in `/staff/admin`; no code or PC setup changes |
| Add departments | Add department rows; student import handles them |
| Adjust slot timings or `16:00` cutoff | Update `time_slots` rows / `.env`; no code change needed |
| More concurrent users | Raise Uvicorn workers (up to CPU count) and PostgreSQL connection limit |
| Data growth | Yearly partitioning of `entries` by `starts_at` if needed |
| Sub-servers per block | Add FastAPI instances sharing the **same central PostgreSQL** and **`SECRET_KEY`** |
| Server load | Move PostgreSQL to its own machine; only `DATABASE_URL` in `.env` changes |
| Reliability | Standby PostgreSQL replica and second app server behind Caddy (optional) |

---

## 10. Delivery plan (delta from existing prototype)

Most backend modules (FastAPI app, auth, RBAC, PostgreSQL exclusion constraint, staff/admin UI, reports, CSV exports, and pytest suite) are **already implemented** in the current repository. Remaining work to reach v1.3:

| Phase | Target | Output |
| --- | --- | --- |
| 1. Schema & config delta | Week 1 | Migration `0002` (`time_slots`, global `UNIQUE system_number`, drop `token_hash`, `Entry.slot_id`, `Entry.system_id NOT NULL`), env cutoff config (`16:00`, `12:35`, `13:30`) |
| 2. Student flow delta | Week 1–2 | Fixed-URL form (no `?s=`/`?l=`/laptop mode), PC number input + `/api/systems/{num}`, 3 slot checkboxes with defaults, atomic multi-slot `POST /api/entries`, `16:00` cutoff |
| 3. Staff & admin delta | Week 2 | Enforce **HOD read-only** (`403` on edit/cancel), allow editing **`system_number`**, add `system_number`/`slot_id` filters, add `POST /api/admin/systems/import`, fix audit-log naive dates + `staff.js` CSV-error escaping + full edit diff audit |
| 4. Campus deploy & demo | Week 3 | Linux `systemd` units + internal-CA `Caddyfile` + `backup-linux.sh`, VirtualBox `labnet` demo (`20.1.1.1:8090` portal stand-in + `20.1.1.10` server + lab PC VMs), updated pytest suite |
| 5. Pilot | Weeks 4–5 | One CSE lab, metrics measured, feedback collected |
| 6. Rollout | Week 6+ | Remaining labs in batches (upload PC CSV in `/staff/admin`) |

---

## 11. Approval needed from the college

- [ ] All campus subnets/VLANs and subnet mask (`ALLOWED_NETS`)
- [ ] Confirmation that `20.1.1.x` is strictly internal campus space (no conflict with public sites)
- [ ] One fixed IP for the entry server (proposed `20.1.1.10`) outside the DHCP pool
- [ ] DNS name `labs.<college-domain>` pointing to the entry server
- [ ] Captive portal post-login redirect to `https://labs.<college-domain>/` — confirm whether it can apply **only to lab PCs/subnets**
- [ ] HTTPS certificate: college internal CA or Caddy internal CA installed on lab PCs (OS + Firefox store on Linux)
- [ ] Complete CSV list of globally unique numeric PC numbers (`system_number, lab_code`)
- [ ] Student list CSV from college office, refreshed each semester
- [ ] Confirmation of slot timings (`09:00–10:40`, `10:55–12:30`, `13:30–16:00`), lunch defaults (`12:35` / `13:30`), and `16:00` cutoff
- [ ] Owner of the server and named maintainer after launch
- [ ] Retention period for entries
- [ ] Pilot lab selection

---

## 12. Open questions

1. Which lab will be the pilot?
2. What is the exact digit range/format of PC numbers across the entire college (e.g., always 4 digits like `1851`–`2999`, or variable)?
3. Can the captive portal (`20.1.1.1:8090`) redirect **only lab PCs** to `https://labs.<college-domain>/` after login, or would it apply campus-wide?
4. Between `12:35` and `13:29` (lunch window), confirm whether leaving all checkboxes unchecked by default is preferred.
5. Do any labs have hours outside `09:00–16:00` (which would need a different `time_slots` mapping)?
6. Will the college IT team run the server, or will the student team operate it with IT supervision?
