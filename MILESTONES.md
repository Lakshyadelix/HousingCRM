# HousingCRM: Milestones

Each milestone adds one **layer of how a CRM works**, ships with automated tests, and has a short manual
check you can do in the browser. A milestone is done only when its automated tests pass and you have run the manual checks yourself.

| # | Milestone | CRM concept you learn | Status |
|---|---|---|---|
| M0 | Walking skeleton | Request → server → DB → response | ✅ Done (2026-11-30) |
| M1 | Data model & migrations | Entities, relationships, constraints, schema evolution | ✅ Done (2026-11-30) |
| M2 | Properties, units & tenants | CRUD, validation, layered architecture, search & pagination | ⏳ Next |
| M3 | Users, login & roles | Authentication, sessions, password hashing, permissions (RBAC) | ⬜ |
| M4 | Audit log | Change tracking: who changed what, when, before/after | ⬜ |
| M5 | Leases & rent tracking | Contract lifecycle, ledgers, scheduled charges, arrears | ⬜ |
| M6 | Maintenance requests | Workflows / state machines, assignment, SLAs | ⬜ |
| M7 | Reporting dashboard | SQL aggregation, KPIs, charts | ⬜ |
| M8 | Import/export, backups & v1.0 | Data portability, operations, release | ⬜ |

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
- [ ] <http://localhost:8000> shows "HousingCRM v0.1.0"
- [ ] <http://localhost:8000/health> returns `"status": "ok"` and `"schema_version": "001"`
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

## M2: Properties, units & tenants

**Goal:** The first real CRM screens: create, list, search, view, edit and archive records.

**Deliverables**
- [ ] Layered code: `routes` (HTTP) → `services` (business rules) → `repositories` (SQL)
- [ ] Pydantic schemas for input validation (required fields, email format, postcode, etc.)
- [ ] JSON API: `/api/properties`, `/api/units`, `/api/tenants` (list / get / create / update)
- [ ] Web UI: base layout and navigation, tenants list with search and pagination, tenant detail and edit form, properties and units pages
- [ ] "Archive" instead of delete where history matters (tenant → `former`)
- [ ] Friendly error messages (404 page, validation errors shown on forms)

**Acceptance tests**
- [ ] Automated: CRUD round-trips, validation rejects bad input (422), search finds by name/email, pagination limits results, a 404 for missing records
- [ ] Manual: add a tenant in the UI → it appears in the list → search for it → edit the phone number → change is saved

---

## M3: Users, login & roles

**Goal:** Only staff can use the CRM, and what they can do depends on their role.

**Deliverables**
- [ ] Password hashing with `hashlib.scrypt` + per-user salt (never store plain passwords)
- [ ] Login/logout pages; session stored in a signed, HTTP-only cookie
- [ ] Roles: `admin` (everything + user management), `manager` (edit records), `viewer` (read-only)
- [ ] Permission checks on every route (both API and UI)
- [ ] `python -m app.cli create-user` command; user management page for admins
- [ ] CSRF protection on forms

**Acceptance tests**
- [ ] Automated: wrong password rejected, unauthenticated requests redirected/401, viewer gets 403 on edits, deactivated user can't log in, password hash is not the password
- [ ] Manual: log in as each seeded role and confirm what is and isn't allowed

---

## M4: Audit log

**Goal:** Every change to every record is recorded automatically: who, what, when, old value and new value.

**Deliverables**
- [ ] Audit writer in the service layer: computes a field-by-field diff and writes it to `audit_log` **in the same transaction** as the change
- [ ] Logs create / update / archive / login / failed-login events, with the user and IP
- [ ] "History" panel on every record's detail page
- [ ] Admin audit viewer: filter by user, entity type, date range

**Acceptance tests**
- [ ] Automated: editing a tenant writes exactly one audit row with the correct before/after; a failed change writes no audit row (rollback); audit rows can't be edited
- [ ] Manual: edit a tenant's phone → history panel shows "phone: old → new, by <you>, <time>"

---

## M5: Leases & rent tracking

**Goal:** Put tenants into units on a lease, charge rent automatically and track who has paid.

**Deliverables**
- [ ] Lease lifecycle: draft → active → ended/terminated; activating sets the unit to `occupied`, ending sets it to `vacant`
- [ ] Rent schedule generator: creates `rent_charges` up to today for every active lease, and is safe to re-run (idempotent)
- [ ] Record payments (amount, date, method, reference)
- [ ] Tenant/lease ledger statement: charges, payments and running balance
- [ ] Arrears list: who owes what, and how many days overdue
- [ ] Money formatting helpers (minor units ↔ display)

**Acceptance tests**
- [ ] Automated: generator creates the correct due dates (monthly/weekly, month-end edge cases); re-running creates no duplicates; balance = charges − payments; can't activate a second lease on an occupied unit
- [ ] Manual: create a lease → generate rent → record a part-payment → statement shows the correct outstanding balance

---

## M6: Maintenance requests

**Goal:** Track repair jobs through a defined workflow.

**Deliverables**
- [ ] State machine: `open → assigned → in_progress → resolved → closed` (plus `on_hold` and `cancelled`); illegal jumps are rejected
- [ ] New migration `002_maintenance_notes.sql`: a timeline of notes/updates per request
- [ ] Assign to a contractor, record the cost, set `resolved_at` automatically
- [ ] SLA by priority (e.g. emergency 24h, high 3 days); overdue requests flagged
- [ ] Maintenance board UI: filter by status, priority and property

**Acceptance tests**
- [ ] Automated: every allowed transition works and every illegal one fails; resolving sets `resolved_at`; overdue calculation is correct; migration 002 applies cleanly on an M1 database
- [ ] Manual: log a request → assign → start → resolve → close, adding a note at each step

---

## M7: Reporting dashboard

**Goal:** One page that tells a property manager how the business is doing.

**Deliverables**
- [ ] KPIs: occupancy %, monthly rent roll, total arrears, collection rate, open maintenance count, average resolution time
- [ ] Charts (Chart.js): rent collected vs due per month, arrears aging buckets (0–30/31–60/61–90/90+ days), maintenance by status/category
- [ ] Leases expiring in the next 60 days
- [ ] Filter by property and date range
- [ ] All numbers computed with SQL aggregation (`GROUP BY`, `SUM`, `CASE`), with no row-by-row Python loops

**Acceptance tests**
- [ ] Automated: each KPI returns a known value on a fixed test dataset
- [ ] Manual: record a payment → the dashboard's arrears and collection rate change accordingly

---

## M8: Import/export, backups & v1.0

**Goal:** Make it safe and practical to run for real.

**Deliverables**
- [ ] CSV import for tenants and properties, with row-level validation errors
- [ ] CSV export of any list view
- [ ] `python -m app.cli backup`: consistent online backup using SQLite's backup API; plus `restore`
- [ ] Structured logging and friendly 500 error page
- [ ] Final README user guide, with screenshots
- [ ] *(Optional)* Free hosting walkthrough

**Acceptance tests**
- [ ] Automated: import of a CSV with 1 bad row imports the good rows and reports the bad one; backup → restore round-trip preserves all data
- [ ] Manual: export tenants to CSV, open it in Excel/LibreOffice, then take and restore a backup
