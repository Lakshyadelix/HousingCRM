# HousingCRM: Milestones

Each milestone adds one **layer of how a CRM works**, ships with automated tests, and has a short manual
check you can do in the browser. A milestone is done only when its automated tests pass and you have run the manual checks yourself.

> **Status (2026-12-01):** M2–M12 were built with passing automated tests (196 in total) and a git commit each. The manual checks below are left unticked for you to run; [docs/TESTING_GUIDE.md](docs/TESTING_GUIDE.md) walks through all of them step by step, from M0.

| # | Milestone | CRM concept you learn | Status |
|---|---|---|---|
| M0 | Walking skeleton | Request → server → DB → response | ✅ Done (2026-11-30) |
| M1 | Data model & migrations | Entities, relationships, constraints, schema evolution | ✅ Done (2026-11-30) |
| M2 | Properties, units & tenants | CRUD, validation, layered architecture, search & pagination | ✅ Built (2026-12-01), awaiting your manual check |
| M3 | Users, login & roles | Authentication, sessions, password hashing, permissions (RBAC) | ✅ Built (2026-12-01), awaiting your manual check |
| M4 | Audit log | Change tracking: who changed what, when, before/after | ✅ Built (2026-12-01), awaiting your manual check |
| M5 | Leases & rent tracking | Contract lifecycle, ledgers, scheduled charges, arrears | ✅ Built (2026-12-01), awaiting your manual check |
| M6 | Maintenance requests | Workflows / state machines, assignment, SLAs | ✅ Built (2026-12-01), awaiting your manual check |
| M7 | Reporting dashboard | SQL aggregation, KPIs, charts | ✅ Built (2026-12-01), awaiting your manual check |
| M8 | Import/export, backups & v1.0 | Data portability, operations, release | ✅ Built (2026-12-01), awaiting your manual check |
| M9 | Hosting (free public demo) | Production config, secrets, security headers, reverse proxies, deploys | ✅ Code ready (2026-12-01); you create the GitHub/Render accounts |
| M10 | Email reminders | Transactional outbox, idempotent jobs, retries | ✅ Built (2026-12-01), awaiting your manual check |
| M11 | Document uploads | File storage, upload attacks, safe downloads | ✅ Built (2026-12-01), awaiting your manual check |
| M12 | Tenant portal | Multi-tenant data scoping, IDOR, invitations, table rebuilds | ✅ Built (2026-12-01), awaiting your manual check |

Run every test so far with:
```powershell
.\.venv\Scripts\python.exe -m pytest
```

---

## M0: Walking skeleton ✅

**Goal:** The thinnest possible end-to-end slice: a server that answers HTTP requests and talks to a database.

**Deliverables**
- [x] Virtual environment and pinned `requirements.txt`
- [x] App factory `create_app(settings)` in `app/main.py`
- [x] Settings from environment variables (`app/config.py`)
- [x] Per-request DB connection dependency (`app/deps.py`)
- [x] `/health` endpoint, landing page, auto-generated `/docs`
- [x] pytest setup with isolated temp databases

**Automated tests:** `tests/test_m0_health.py` (3 tests)

**Manual checks**
- [ ] Start the server: `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload`
- [ ] <http://localhost:8000> redirects to the login page (since M3) and then the dashboard (since M7)
- [ ] <http://localhost:8000/health> returns `"status": "ok"` and `"schema_version": "002"` (it was "001" until M6 added a migration)
- [ ] <http://localhost:8000/docs> opens the Swagger UI and "Try it out" on `/health` works

---

## M1: Data model & migrations ✅

**Goal:** Design the tables a tenancy CRM needs, and a safe way to change them over time.

**Deliverables**
- [x] `001_initial_schema.sql` with 10 business tables, indexes and triggers
- [x] Migration runner: ordered, run-once, transactional, with rollback on failure
- [x] DB-enforced rules: foreign keys, CHECK constraints, one active lease per unit, append-only audit log, auto `updated_at`
- [x] Demo seed data and the `app.cli` admin tool (`migrate`, `seed`, `status`, `reset`)

**Automated tests:** `tests/test_m1_migrations.py` (4) + `tests/test_m1_schema.py` (12)

**Manual checks**
- [ ] `.\.venv\Scripts\python.exe -m app.cli reset --yes` prints "Demo data loaded."
- [ ] `.\.venv\Scripts\python.exe -m app.cli status` shows 3 properties, 8 units, 8 tenants, 5 leases
- [ ] Run `migrate` again: it says "none (already up to date)"
- [ ] *(Optional)* Open `data/housingcrm.db` in [DB Browser for SQLite](https://sqlitebrowser.org/) (free) and browse the tables

---

## M2: Properties, units & tenants ✅

**Goal:** The first real CRM screens: create, list, search, view, edit and archive records.

**Deliverables**
- [x] Layered code: `routes` (HTTP) → `services` (business rules) → `repositories` (SQL)
- [x] Pydantic schemas for input validation (required fields, email format, postcode, etc.)
- [x] JSON API: `/api/properties`, `/api/units`, `/api/tenants` (list / get / create / update)
- [x] Web UI: base layout and navigation, tenants list with search and pagination, tenant detail and edit form, properties and units pages
- [x] "Archive" instead of delete where history matters (tenant → `former`)
- [x] Friendly error messages (404 page, validation errors shown on forms)

**Automated tests:** `tests/test_m2_records.py` (27 tests)

**Acceptance tests**
- [x] Automated: CRUD round-trips, validation rejects bad input (422), search finds by name/email, pagination limits results, a 404 for missing records
- [ ] Manual: add a tenant in the UI → it appears in the list → search for it → edit the phone number → change is saved

---

## M3: Users, login & roles ✅

**Goal:** Only staff can use the CRM, and what they can do depends on their role.

**Deliverables**
- [x] Password hashing with `hashlib.scrypt` + per-user salt (never store plain passwords)
- [x] Login/logout pages; session stored in a signed, HTTP-only cookie
- [x] Roles: `admin` (everything + user management), `manager` (edit records), `viewer` (read-only)
- [x] Permission checks on every route (both API and UI)
- [x] `python -m app.cli create-user` command; user management page for admins
- [x] CSRF protection on forms

**Automated tests:** `tests/test_m3_auth.py` (22 tests)

**Acceptance tests**
- [x] Automated: wrong password rejected, unauthenticated requests redirected/401, viewer gets 403 on edits, deactivated user can't log in, password hash is not the password
- [ ] Manual: log in as each seeded role and confirm what is and isn't allowed

---

## M4: Audit log ✅

**Goal:** Every change to every record is recorded automatically: who, what, when, old value and new value.

**Deliverables**
- [x] Audit writer in the service layer: computes a field-by-field diff and writes it to `audit_log` **in the same transaction** as the change
- [x] Logs create / update / archive / login / failed-login events, with the user and IP
- [x] "History" panel on every record's detail page
- [x] Admin audit viewer: filter by user, entity type, date range

**Automated tests:** `tests/test_m4_audit.py` (11 tests)

**Acceptance tests**
- [x] Automated: editing a tenant writes exactly one audit row with the correct before/after; a failed change writes no audit row (rollback); audit rows can't be edited
- [ ] Manual: edit a tenant's phone → history panel shows "phone: old → new, by <you>, <time>"

---

## M5: Leases & rent tracking ✅

**Goal:** Put tenants into units on a lease, charge rent automatically and track who has paid.

**Deliverables**
- [x] Lease lifecycle: draft → active → ended/terminated; activating sets the unit to `occupied`, ending sets it to `vacant`
- [x] Rent schedule generator: creates `rent_charges` up to today for every active lease, and is safe to re-run (idempotent)
- [x] Record payments (amount, date, method, reference)
- [x] Tenant/lease ledger statement: charges, payments and running balance
- [x] Arrears list: who owes what, and how many days overdue
- [x] Money formatting helpers (minor units ↔ display)

**Automated tests:** `tests/test_m5_leases.py` (18 tests)

**Acceptance tests**
- [x] Automated: generator creates the correct due dates (monthly/weekly, month-end edge cases); re-running creates no duplicates; balance = charges − payments; can't activate a second lease on an occupied unit
- [ ] Manual: create a lease → generate rent → record a part-payment → statement shows the correct outstanding balance

---

## M6: Maintenance requests ✅

**Goal:** Track repair jobs through a defined workflow.

**Deliverables**
- [x] State machine: `open → assigned → in_progress → resolved → closed` (plus `on_hold` and `cancelled`); illegal jumps are rejected
- [x] New migration `002_maintenance_notes.sql`: a timeline of notes/updates per request
- [x] Assign to a contractor, record the cost, set `resolved_at` automatically
- [x] SLA by priority (e.g. emergency 24h, high 3 days); overdue requests flagged
- [x] Maintenance board UI: filter by status, priority and property

**Automated tests:** `tests/test_m6_maintenance.py` (17 tests)

**Acceptance tests**
- [x] Automated: every allowed transition works and every illegal one fails; resolving sets `resolved_at`; overdue calculation is correct; migration 002 applies cleanly on an M1 database
- [ ] Manual: log a request → assign → start → resolve → close, adding a note at each step

---

## M7: Reporting dashboard ✅

**Goal:** One page that tells a property manager how the business is doing.

**Deliverables**
- [x] KPIs: occupancy %, monthly rent roll, total arrears, collection rate, open maintenance count, average resolution time
- [x] Charts (Chart.js): rent collected vs due per month, arrears aging buckets (0–30/31–60/61–90/90+ days), maintenance by status/category
- [x] Leases expiring in the next 60 days
- [x] Filter by property (date range: the charts use fixed 12-month / 90-day windows; `as_of` is available in the API)
- [x] All numbers computed with SQL aggregation (`GROUP BY`, `SUM`, `CASE`), with no row-by-row Python loops

**Automated tests:** `tests/test_m7_dashboard.py` (10 tests)

**Acceptance tests**
- [x] Automated: each KPI returns a known value on a fixed test dataset
- [ ] Manual: record a payment → the dashboard's arrears and collection rate change accordingly

---

## M8: Import/export, backups & v1.0 ✅

**Goal:** Make it safe and practical to run for real.

**Deliverables**
- [x] CSV import for tenants and properties, with row-level validation errors
- [x] CSV export of any list view
- [x] `python -m app.cli backup`: consistent online backup using SQLite's backup API; plus `restore`
- [x] Structured logging and friendly 500 error page
- [x] Final README user guide (screenshots left out to keep the repo small)
- [x] Free hosting walkthrough: moved to M9

**Automated tests:** `tests/test_m8_operations.py` (21 tests)

**Acceptance tests**
- [x] Automated: import of a CSV with 1 bad row imports the good rows and reports the bad one; backup → restore round-trip preserves all data
- [ ] Manual: export tenants to CSV, open it in Excel/LibreOffice, then take and restore a backup

---

## M9: Hosting (free public demo) ✅

**Goal:** A public link anyone can open, without weakening security.

**Deliverables**
- [x] `HOUSINGCRM_ENV=production`: refuses to start without a strong secret key; HTTPS-only cookies; HSTS
- [x] Security headers on every response: Content-Security-Policy (no inline scripts), `X-Frame-Options`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`
- [x] Inline JavaScript moved to `/static/app.js` and `/static/dashboard.js`, so the CSP can forbid inline scripts
- [x] Demo mode: fresh demo data on every start; demo banner; shared manager/viewer logins on the login page; shared accounts can't be locked out or re-passworded; admin password only from an env var
- [x] `render.yaml` Blueprint (Render free tier) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
- [ ] You: push to GitHub and create the Render service (steps in DEPLOYMENT.md)

**Automated tests:** `tests/test_m9_hosting.py` (9 tests)

**Acceptance tests**
- [x] Automated: production refuses a weak key; headers present; demo restart restores the data; admin's published password is rejected in demo mode
- [x] Checked locally in production + demo mode: charts and HTMX run under the CSP, and the real client IP is logged behind a proxy
- [ ] Manual: the Render URL's `/health` is OK, the login page shows the demo logins, and admin works only with your private password

---

## M10: Email reminders ✅

**Goal:** The CRM chases arrears and overdue repairs by itself, without ever sending the same email twice.

**Deliverables**
- [x] `outbox_emails` table (migration 003) with a unique de-duplication key per message
- [x] Rent reminders at 3 / 14 / 30 days overdue to the primary tenant; overdue-repair alerts to managers and admins
- [x] Delivery via `outbox` (local) or `smtp`; failures recorded and retried up to 5 times
- [x] Outbox page, *Run reminders now*, emails on record pages, `send-reminders` CLI

**Automated tests:** `tests/test_m10_reminders.py` (12 tests)

**Acceptance tests**
- [x] Automated: each stage is sent once; running twice sends nothing new; tenants without email are reported; failed sends retry
- [ ] Manual: click *Run reminders now* and read the rent reminder and repair alert in the Outbox

---

## M11: Document uploads ✅

**Goal:** Keep the tenancy agreement and repair photos with the records they belong to, safely.

**Deliverables**
- [x] `documents` table (migration 004) and a Documents panel on tenant, lease and maintenance pages
- [x] Type checked from file contents; random stored names; size limit; sandboxed downloads
- [x] Upload/delete audited; backups and restores include the files; demo seeds a PDF and a photo

**Automated tests:** `tests/test_m11_documents.py` (12 tests)

**Acceptance tests**
- [x] Automated: a web page renamed `.pdf` is refused; `../../` names are cleaned; viewers can't upload; backup → restore brings files back
- [ ] Manual: upload a photo to a repair and a PDF to a lease, preview and download them, then delete one

---

## M12: Tenant portal ✅

**Goal:** Tenants log in to see their balance, report repairs and follow them, and can never see anyone else's records.

**Deliverables**
- [x] Migration 005: `tenant` role + `tenant_id` on users (table rebuild), `visible_to_tenant` on notes, `portal_invites`
- [x] Staff-only wall on every staff route; tenants are redirected to `/portal`
- [x] Invite by email (hashed, single-use, expiring token), resend, switch access off/on
- [x] Portal: tenancies and balances, statement, repairs (report, follow, message, photos), documents, password change
- [x] Shared vs internal work-log notes; portal link in rent reminders; demo tenant login for Amara

**Automated tests:** `tests/test_m12_portal.py` (19 tests)

**Acceptance tests**
- [x] Automated: a tenant is refused by every staff route; other tenants' ids give 404; a tenant can't log a repair on another flat; the previous tenant's repairs are hidden; internal notes never show; invite links are single-use, expire, and are cancelled by a re-invite; the users table rebuild keeps everyone and every reference
- [x] Checked in the browser (demo mode): Amara's portal, reporting a repair and messaging, inviting Ben from the staff side and setting his password from the emailed link
- [ ] Manual: run the M12 steps in [docs/TESTING_GUIDE.md](docs/TESTING_GUIDE.md)