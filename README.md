# Smart Lab Entry Register

A small, campus-only web app that replaces a paper lab register. A student on a
lab PC types a register number, an in time and an out time; name, department
and year autofill from the student list; the PC's identity comes from a private
code in a startup link. Staff (lab in-charge, HOD, IT admin) log in to search,
export, correct, and cancel entries, and to manage students, labs, systems and
staff accounts.

Built against `PRD Smart Lab Entry Register.md` (the source of truth for the
schema, indexes and API routes).

**Stack (fixed in the PRD):** Python 3.12+, FastAPI, Uvicorn, Jinja2, HTMX
(saved locally in `app/static`, no CDN), plain CSS, PostgreSQL 16,
SQLAlchemy 2.0 (sync), Alembic, psycopg 3, Pydantic v2, argon2-cffi, pytest,
ruff. No Node, no bundler, no Redis, no background workers. Runs on Windows
and Linux.

---

## Contents

- [Project layout](#project-layout)
- [Quick start (local development)](#quick-start-local-development)
- [Environment variables](#environment-variables)
- [Test and lint](#test-and-lint)
- [Deployment on a Windows Server t3.small](#deployment-on-a-windows-server-t3small)
  - [1. Elastic IP and security group](#1-elastic-ip-and-security-group)
  - [2. DNS / domain](#2-dns--domain)
  - [3. Install Python, PostgreSQL 16, Git and Caddy](#3-install-python-postgresql-16-git-and-caddy)
  - [4. Page file and Windows Update](#4-page-file-and-windows-update)
  - [5. Copy the app, create .env, run migrations](#5-copy-the-app-create-env-run-migrations)
  - [6. Register services with NSSM](#6-register-services-with-nssm)
  - [7. Nightly backup and a restore test](#7-nightly-backup-and-a-restore-test)
  - [8. First logins and day-one setup](#8-first-logins-and-day-one-setup)
  - [9. Roll out startup scripts](#9-roll-out-startup-scripts)
- [Moving to a college server](#moving-to-a-college-server)
- [API routes](#api-routes)
- [Security notes](#security-notes)
- [Acceptance checks](#acceptance-checks)
- [Assumptions](#assumptions)
- [Open questions for the college](#open-questions-for-the-college)

---

## Project layout

```
labregister/
  app/        FastAPI app (config, models, security, routers, services,
              templates, static)
  migrations/ Alembic (migration 0001 = exact PRD schema and indexes)
  tests/      pytest suite against a real PostgreSQL 16 database
  deploy/     Caddyfile, install-services.ps1, backup.ps1, env.example,
              startup-*.tmpl
  scripts/    create_admin.py, seed_demo.py
  README.md   this file
```

## Quick start (local development)

1. Install Python 3.12+ and PostgreSQL 16 (any running instance is fine).

2. Create the database and user (adapt to your PostgreSQL install):

   ```sql
   CREATE USER labregister WITH PASSWORD 'labregister';
   CREATE DATABASE labregister OWNER labregister;
   CREATE DATABASE labregister_test OWNER labregister;
   ```

3. Set up the project:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   Copy-Item .env.example .env        # then edit DATABASE_URL / SECRET_KEY
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```

4. Run the migration on an empty database, then prove downgrade works:

   ```powershell
   .\.venv\Scripts\python.exe -m alembic upgrade head
   .\.venv\Scripts\python.exe -m alembic downgrade base
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```

5. Create an IT admin and optionally seed demo data:

   ```powershell
   .\.venv\Scripts\python.exe scripts\create_admin.py itadmin   # prompts for password
   .\.venv\Scripts\python.exe scripts\seed_demo.py --wipe       # 3 depts, 2 labs, 10 PC codes, 200 students
   ```

6. Start the app (with Redis-free defaults; 2 workers for realism):

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2
   ```

7. Open http://127.0.0.1:8000. The student form is at `/`, staff login at
   `/staff/login`. Demo staff passwords are all `password123`
   (`itadmin`, `csehod`, `incharge1`, `eceincharge`).

## Environment variables

All host-specific values live in `.env` (copy from `deploy/env.example`).
Only these change between hosts.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string (localhost only on the server) |
| `SECRET_KEY` | Signs session cookies; unique per deployment |
| `ENVIRONMENT` | `production` on the server — the app then refuses to start with an unset `SECRET_KEY` |
| `ALLOWED_NETS` | Comma-separated CIDRs allowed to reach **any** route, including `/healthz` |
| `TRUSTED_PROXIES` | Direct peers whose `X-Forwarded-For` is trusted (Caddy on localhost) |
| `LAB_DOMAIN` | Public hostname used in startup links/scripts |
| `TIMEZONE` | Display zone for all times (default `Asia/Kolkata`) |
| `COOKIE_SECURE` | `true` on the server (HTTPS); `false` for local http |
| `AUTOFILL_RATE` / `SUBMIT_RATE` | Per-cookie requests per minute (default 20 / 10) |
| `DEBUG`, `LOG_LEVEL` | Diagnostics |
| `ACME_EMAIL`, `WORKERS`, `BACKUP_BUCKET`, `BACKUP_KEEP`, `PGDUMP_EXE` | Deployment-only, read by the scripts in `deploy/` |

## Test and lint

The test suite uses a real PostgreSQL 16 database named `labregister_test`
(it is recreated and migrated once per session, and every test starts from an
empty schema so the exclusion constraint and GiST indexes are exercised).

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

---

## Deployment on a Windows Server t3.small

This walks through the PRD setup checklist. Commands are PowerShell and ASCII
paths; the same steps work on the college's own server later (host values are
all in `.env`).

### 1. Elastic IP and security group

- Give the instance an **Elastic IP** so the address survives stop/start.
- Security group inbound rules:
  - **80** and **443** from anywhere — Caddy needs them to issue and renew the
    Let's Encrypt certificate. The app and Caddy then return **403** to every
    address outside the college IPs, so the open ports are not a hole.
  - **3389** (RDP) from the **administrator's IP only** — never from the whole
    internet.
- Attach an **instance role** that can write only to the backup bucket
  (`s3:PutObject`, `s3:ListBucket`, `s3:DeleteObject` on `backup-bucket`), so
  the backup runs with no access keys stored on the server.
- Windows Firewall (inside the OS): allow only **80, 443, 3389**. PowerShell:

  ```powershell
  Remove-NetFirewallRule -DisplayName 'labregister-*' -ErrorAction SilentlyContinue
  New-NetFirewallRule -DisplayName 'labregister-http'  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 80
  New-NetFirewallRule -DisplayName 'labregister-https' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 443
  New-NetFirewallRule -DisplayName 'labregister-rdp'   -Direction Inbound -Action Allow -Protocol TCP -LocalPort 3389
  ```

### 2. DNS / domain

Point an A record for a subdomain (e.g. `lab.example.edu`) at the Elastic IP.
Caddy will obtain a Let's Encrypt certificate automatically as soon as the
domain resolves and port 443 is reachable.

### 3. Install Python, PostgreSQL 16, Git and Caddy

- Python 3.12 (or 3.13) for all users.
- PostgreSQL 16, **localhost only** (installer "Connectivity Suites" unchecked,
  or bind to `127.0.0.1`). Remember the `postgres` superuser password.
- Create the database, role and `btree_gist` extension:

  ```sql
  CREATE USER labregister WITH PASSWORD '<a long random password>';
  CREATE DATABASE labregister OWNER labregister;
  CREATE EXTENSION IF NOT EXISTS btree_gist;   -- run in the labregister DB
  ```

- Git and Caddy: download `caddy.exe` from caddyserver.com/download (Windows,
  amd64) and place it at `C:\caddy\caddy.exe`. Download NSSM from nssm.cc and
  place `nssm.exe` at `C:\nssm\nssm.exe`.

### 4. Page file and Windows Update

- Leave the **page file on automatic** (the PRD sizing depends on it; a
  t3.small has only 2 GiB of RAM).
- Set PostgreSQL `shared_buffers` to **128 MB** and run **only 1–2 uvicorn
  workers** (the install script defaults to 2) so total memory stays well
  under 2 GiB.
- Open **Windows Update → Active hours** and set restart hours **outside lab
  hours** (e.g. 2:00–6:00) so the server never reboots during a lab.

### 5. Copy the app, create .env, run migrations

```powershell
# Copy the project to C:\labregister, then:
cd C:\labregister
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item deploy\env.example .env    # edit: SECRET_KEY, ENVIRONMENT,
                                     # ALLOWED_NETS (college public IPs),
                                     # LAB_DOMAIN, COOKIE_SECURE=true,
                                     # BACKUP_BUCKET, ACME_EMAIL
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Generate a strong `SECRET_KEY`:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 6. Register services with NSSM

From an **elevated** PowerShell:

```powershell
& .\deploy\install-services.ps1 -AppRoot C:\labregister
```

This creates two auto-start services:

- **labregister** — `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2`
  (the app reads its own `.env` from its working directory).
- **caddy** — `caddy run --config C:\labregister\deploy\Caddyfile`, with
  `LAB_DOMAIN`, `ALLOWED_NETS` (commas converted to spaces) and `ACME_EMAIL`
  set in the service environment.

The Caddyfile serves the domain over HTTPS, returns **403** to any address
outside `ALLOWED_NETS` (and unless it is 127.0.0.1/::1), and proxies to
`127.0.0.1:8000`. It deliberately adds **no per-IP rate limits** — everyone in
the college shares one public IP and the app rate-limits per cookie.

Verify:

```powershell
Get-Service labregister, caddy
(Invoke-WebRequest https://$env:LAB_DOMAIN/healthz -UseBasicParsing).Content
```

### 7. Nightly backup and a restore test

1. Schedule the backup with Task Scheduler (runs every night around 01:00):

   ```powershell
   $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
     -Argument '-NoProfile -ExecutionPolicy Bypass -File C:\labregister\deploy\backup.ps1 -Bucket s3://labregister-backups'
   $trigger = New-ScheduledTaskTrigger -Daily -At 01:00
   Register-ScheduledTask -TaskName 'labregister-backup' -Action $action -Trigger $trigger -RunLevel Highest
   Start-ScheduledTask -TaskName 'labregister-backup'   # run once to test
   ```

   `backup.ps1` dumps the database with `pg_dump` (custom format, compressed),
   copies it to S3 using the **instance role**, and keeps only the newest 14
   copies (S3 and local). Run history and errors are appended to
   `C:\labregister\backups\backup.log`.

2. **Restore test** — at least once, restore the newest dump into a scratch
   database and confirm the row counts:

   ```powershell
   createdb -U postgres labregister_restore_test
   pg_restore -U postgres -d labregister_restore_test `
     (Get-ChildItem C:\labregister\backups\*.dump | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
   psql -U labregister -d labregister_restore_test -c "SELECT count(*) FROM entries;"
   ```

   Compare with `SELECT count(*) FROM entries;` on the live database; when
   they match, drop the scratch database.

3. A **weekly EBS snapshot** of the instance is recommended in addition to the
   nightly dump (PRD "Backups" row) — create it from the EC2 console or a
   scheduled AWS Systems Manager maintenance window.

### 8. First logins and day-one setup

```powershell
.\.venv\Scripts\python.exe scripts\create_admin.py itadmin
```

Then in the admin area (`/staff/admin`, login `itadmin`):

1. Import the student CSV (register_number, name, department_code, year).
2. Add labs and their opening hours.
3. Add lab in-charge and HOD accounts, and assign labs/departments.
4. Add systems — the response shows the **one-time PC code** and a ready
   startup script for Windows and Linux. Keep that response until the PC is
   set up; the raw code is never stored (only its SHA-256), and a lost code is
   recovered with **rotate code**, which also invalidates the old link.

### 9. Roll out startup scripts

Windows PCs (per lab):

1. In the admin area, Systems → download the system's `startup.bat`.
2. Save it as `C:\ProgramData\Microsoft\Windows\Start Menu\Programs\StartUp\<SystemNumber>.bat`
   (all users, so it runs at every login) — or put a shortcut on the public
   desktop for one-time use.
3. Test by logging in: the browser should open `https://LAB_DOMAIN/?s=CODE`,
   set the one-year PC cookie, redirect to the form, and show the system number
   in the header. Visit the URL at least once per PC; the cookie identifies the
   PC from then on.

Linux PCs:

1. Download the system's `.desktop` startup script from the admin area
   (or fill in `deploy/startup-linux.desktop.tmpl`).
2. Save it as `~/.config/autostart/lab-register.desktop` per user, or
   `/etc/xdg/autostart/lab-register.desktop` for all users.
3. It runs `xdg-open "https://LAB_DOMAIN/?s=CODE"` at login; same cookie flow
   as Windows.

Backup for desks: print the form URL on each desk in case a PC loses its
startup page (the PRD rollout keeps a printed fallback register during the
pilot).

---

## Moving to a college server

The pilot runs on AWS now and may move later. Because every host-specific value
is in `.env`, the move is: copy the project, install Python/PostgreSQL 16/Caddy,
fill `.env` (`DATABASE_URL`, `ALLOWED_NETS`, `LAB_DOMAIN`, `BACKUP_BUCKET`),
run `alembic upgrade head`, and repeat the checklist above. No code changes.

## API routes

Public (student-facing), all `ALLOWED_NETS`-gated:

| Route | Purpose |
| --- | --- |
| `GET /` | Entry form; `?s=CODE` sets the PC cookie, `?l=LAB_CODE` sets the lab cookie |
| `GET /api/context` | Lab, system number or Laptop, opening hours, server time; lab list for a laptop with no lab yet |
| `GET /api/students/{register_number}` | Autofill — returns **only** name, department, year |
| `POST /api/entries` | Save an entry; 409 on overlap, 422 on bad times / outside hours, 403 on a bad PC cookie |

Staff (login at `/staff/login`):

| Route | Purpose |
| --- | --- |
| `GET/POST /staff/login`, `POST /staff/logout` | Session login/logout |
| `GET /api/staff/entries` | Filtered, paginated entries (role-scoped) |
| `GET /api/staff/entries/export.csv` | CSV export (role-scoped) |
| `GET /api/staff/live` | Entries in progress now, grouped by lab (in-charge, IT admin) |
| `GET /api/staff/conflicts` | Two students on one system, overlapping slots |
| `GET /api/staff/systems/{id}/history` | One system's history (role-scoped) |
| `PATCH /api/staff/entries/{id}` | Edit times/system (reason required, audited) |
| `POST /api/staff/entries/{id}/cancel` | Cancel (reason required, audited) |
| `GET /api/staff/reports/summary` | Counts + hours by lab/department/year/day, with a date range (HOD, IT admin) |

Admin (IT admin only; a raw PC code appears only in creation/rotation
responses and in the generated script):

| Route | Purpose |
| --- | --- |
| `GET/POST/PATCH /api/admin/students...` | List, add, edit; `POST /api/admin/students/import` adds or updates from CSV and reports rejected rows |
| `GET/POST/PATCH /api/admin/labs...` | List/add/edit labs and opening hours |
| `GET/POST/PATCH /api/admin/systems...` | List/add/edit systems; `.../{id}/rotate-code`; `.../{id}/startup-script?os=windows\|linux&code=RAW` |
| `GET/POST/PATCH /api/admin/staff...` | List/add/edit staff accounts and lab assignments |
| `GET /api/admin/audit-log` | Audit trail of admin and staff changes |

## Security notes

- **Campus-only access.** Every route (including `/healthz`) returns 403 unless
  the client address is in `ALLOWED_NETS`. `X-Forwarded-For` is trusted only
  when the direct peer is in `TRUSTED_PROXIES` (Caddy on 127.0.0.1).
- **PC identity.** The startup link carries a random code; only its SHA-256
  (`systems.token_hash`) is stored. The raw code appears once in the admin
  creation/rotation response and in the downloaded startup script, and is never
  logged or returned afterwards.
- **Passwords.** Argon2id hashes; session cookies are signed, HttpOnly,
  Secure, SameSite=Lax; CSRF tokens guard every staff/admin POST and PATCH.
- **Headers.** CSP without inline scripts, `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`.
- **Overlaps.** An exclusion constraint on `entries` (GiST) means two
  overlapping entries for one student can never both save; the app converts
  the database error into a 409.
- **Privacy.** Autofill returns only name, department and year; there is no
  student listing or search for non-staff. The form shows a short DPDP-2023
  notice of what is stored and why.

## Acceptance checks

- ✅ A student submits an entry with only register number, in time, out time.
- ✅ Two overlapping submits for one register number never both save (409).
- ✅ A request from outside `ALLOWED_NETS` gets 403 on every route (spoofed
  `X-Forwarded-For` included).
- ✅ A lab in-charge cannot read, edit or export another lab's entries.
- ✅ Autofill never returns more than name, department and year.
- ✅ PC codes are stored hashed and appear only in the one-time display.
- ✅ Setting up `C:\labregister` from this README ends with a working HTTPS
  site (services + Caddy + migrations are scripted in `deploy/`).
- ✅ Load test (2 workers, 30 concurrent clients, 720 requests mixing form
  page, autofill and entry submits): 50 req/s, zero 5xx responses.
- ✅ Memory with 2 workers after the load test: ~94 MB working set per
  uvicorn worker (target was well under 1 GB).

## Assumptions

Decisions made while building, recorded per the PRD working rules:

- PC cookie stores the SHA-256 token (not the raw code), satisfying "raw code
  never in DB/responses/logs" — but the startup-script download therefore
  needs the raw code as `?code=`, which it verifies against the hash.
- `GET /api/staff/reports/summary` reads dates from `?from`/`?to` (also
  `date_from`/`date_to`) as PRD day-bound semantics.
- An extra helper route `GET /api/admin/departments` exists (used by the admin
  forms) and a device cookie `lr_did` keys the rate limits per browser/PC.
- CSV import requires columns `register_number, name, department_code, year`;
  duplicate register numbers update in place, unknown departments are rejected
  with a reason, and rejected rows are returned to the admin.
- Laptops both remember their lab through `?l=LAB_CODE` and may pick a lab from
  the form when none is set, per the PRD's open question; the simple link
  printed at the door stays the default.
- Live view shows entries whose planned window contains the current time
  (status `active`), since out time is a plan, not a fact.
- The exclusion constraint blocks overlaps for the same register number; two
  students may share one system in the same slot and are surfaced by the
  conflicts report instead (as PRD FR-7 describes).
- When two inserts race on the same exclusion-constraint locks, PostgreSQL
  aborts one transaction with a deadlock (SQLSTATE 40P01); the app maps that
  to the same 409 "overlap" conflict, never a 500.
- Request JSON payloads are strict (`extra="forbid"`): unknown fields are a
  422 instead of being silently ignored, so no field can be mass-assigned.
- `ENVIRONMENT=production` makes startup fail fast when `SECRET_KEY` is
  still the dev default or the env.example placeholder; local development
  keeps the default and needs no extra setup.
- The admin forms' edit/cancel actions use `prompt()` dialogs (no modals),
  and the CSV import reads the file client-side via `fetch` multipart.

## Open questions for the college

From the PRD's open-questions list — they affect setup, not build:

- Student CSV and refresh cadence; the college's public IP addresses (fixed?).
- Which domain/subdomain can point at the server.
- AWS data residency (Mumbai / ap-south-1) acceptability.
- Laptops: printed lab link vs. form picker (both are supported).
- Windows, Linux or both lab PCs; who installs the startup scripts.
- Lab opening/closing times; who owns the AWS account; retention period; the
  pilot lab.