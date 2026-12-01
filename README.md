# HousingCRM

A tenancy and property management CRM built from scratch, so you can see how a CRM works underneath.
It covers tenant records, properties and units, leases and rent tracking, maintenance requests,
an audit log and a reporting dashboard.

> **Current version:** 1.0.0 · **Milestones done:** M0–M8, all of them (see [MILESTONES.md](MILESTONES.md))
> **Concepts explained:** [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) · **Manual test plan:** [docs/TESTING_GUIDE.md](docs/TESTING_GUIDE.md)

---

## 1. Tech stack (100% free and open source)

| Layer | Tool | Why this one |
|---|---|---|
| Language | **Python 3.12** | Readable, huge ecosystem, already installed |
| Web framework | **FastAPI** | Routing and request validation, plus free interactive API docs at `/docs` |
| Web server | **Uvicorn** | The ASGI server that listens on a port and runs FastAPI |
| Database | **SQLite** (built into Python) | One file, no server to install. The same SQL ports to PostgreSQL later |
| DB access | **Hand-written SQL** via Python's `sqlite3` | No ORM, so you see exactly what a CRM sends to its database |
| Migrations | **Our own ~60-line runner** (`app/db.py`) | Shows what Alembic/Flyway do internally |
| Validation | **Pydantic** (ships with FastAPI) | Turns incoming JSON/forms into checked Python objects |
| UI | **Jinja2** templates + **HTMX** + hand-written CSS | Server-rendered pages, no JS build step. HTMX powers live search. The CSS (`app/static/app.css`) has light and dark themes |
| Charts | **Chart.js** (from a CDN) | Free charting library for the dashboard |
| Passwords | Python's built-in **hashlib.scrypt** | Industry-standard password hashing with no extra dependency |
| Sessions | Python's built-in **hmac** | Signed cookies, so no session table and no extra library |
| Backups | SQLite's **online backup API** | Consistent snapshots while the app keeps running |
| Tests | **pytest** + **httpx** (FastAPI TestClient) | 145 automated tests, one file per milestone |
| Version control | **Git** | One commit per milestone |

---

## 2. Project structure

```
CRM/
├── app/
│   ├── main.py              # creates the app: routers, middleware, error pages
│   ├── config.py            # settings read from environment variables
│   ├── db.py                # DB connections + migration runner
│   ├── deps.py              # per-request dependencies: DB connection, current user, role checks
│   ├── security.py          # password hashing, signed cookies, role → permission table
│   ├── schemas.py           # Pydantic input models (what valid data looks like)
│   ├── errors.py            # NotFound / ValidationFailed / Conflict / PermissionDenied ...
│   ├── money.py             # pence ↔ "£1,250.00" conversions (the only place rounding happens)
│   ├── backup.py            # backup / verify / restore via SQLite's backup API
│   ├── web.py               # template helpers: render(), redirect() with flash message
│   ├── seed.py              # demo data (incl. demo logins, for local testing only)
│   ├── cli.py               # admin commands (see 4.11)
│   ├── migrations/          # 001_initial_schema.sql, 002_maintenance_notes.sql
│   ├── routes/api/          # JSON endpoints (/api/...)
│   ├── routes/web/          # HTML pages
│   ├── services/            # business rules + audit: one transaction per action
│   ├── repositories/        # ALL the SQL lives here
│   ├── templates/           # Jinja2 HTML
│   └── static/app.css
├── tests/                   # test_m0 ... test_m8, plus conftest.py fixtures
├── docs/HOW_IT_WORKS.md     # "how a CRM works underneath": concept notes
├── docs/TESTING_GUIDE.md    # step-by-step manual test plan, M0 → M8
├── data/                    # the database, secret key and backups (git-ignored)
├── MILESTONES.md            # roadmap + acceptance tests per milestone
├── requirements.txt
└── pyproject.toml           # pytest config
```

---

## 3. Getting started

Run these from the `CRM` folder in PowerShell.

**First-time setup**
```powershell
python -m venv .venv
```
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Create the database with demo data and demo logins**
```powershell
.\.venv\Scripts\python.exe -m app.cli reset --yes
```

**Start the server** (auto-reloads when you edit code)
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```
Then open <http://localhost:8000> and log in. Press `Ctrl+C` to stop.

**Demo logins:** three accounts (admin, manager, viewer) are created by `reset`/`seed`. Their emails and
passwords are listed in `DEMO_USERS` in [app/seed.py](app/seed.py). They are for local testing only:
deactivate them or change their passwords before using the CRM for real.

**Run the tests**
```powershell
.\.venv\Scripts\python.exe -m pytest
```

---

## 4. User guide

### 4.1 Logging in and roles
Everything except `/health` and the login page needs a login. What you can do depends on your role:

| Role | Can view everything | Create / edit records | Import CSV | Manage users, audit log, backups |
|---|---|---|---|---|
| **viewer** | ✅ | ❌ | ❌ | ❌ |
| **manager** | ✅ | ✅ | ✅ | ❌ |
| **admin** | ✅ | ✅ | ✅ | ✅ |

Buttons you aren't allowed to use are hidden; if you try the URL anyway you get a "403 Forbidden" page.
After 5 wrong passwords in 15 minutes an account is locked for 15 minutes. Sessions last 12 hours, and changing
your password logs out your other sessions. Change your own password from your name (top right) → **Account**.

### 4.2 Dashboard (home page)
- **KPIs:** occupancy (occupied ÷ lettable units; "unavailable" units don't count), monthly rent roll, arrears owed,
  collection rate over the last 90 days, open maintenance (and how many are overdue), average time to resolve.
- **Charts:** rent charged vs collected for 12 months, arrears by age (0–30 / 31–60 / 61–90 / 90+ days),
  maintenance by status and by category.
- **Leases ending in the next 60 days**: rows within 14 days are highlighted.
- Use the **All properties** dropdown to filter the whole dashboard to one building.

### 4.3 Properties and units
- **Properties** → **+ New property**. Each property page lists its units, with **+ Add unit**.
- A unit has a label (unique within its property), bedrooms, market rent and a status: vacant, occupied or unavailable.
  Leases set occupied/vacant for you automatically.
- A property or unit can only be deleted while it has no history (no units, leases or maintenance). Otherwise you get a clear message.
- The unit page shows its leases and maintenance requests.

### 4.4 Tenants
- **Tenants**: the search box filters as you type (name, email or phone). You can also filter by status (prospect / active / former).
- **+ New tenant**. Email is optional but must be unique.
- **Archive** sets a tenant to *former* and keeps all their history. A tenant on an active lease can't be archived: end the lease first.
- The tenant page shows their leases and a **History** panel of every change.

### 4.5 Leases
1. **Leases → + New lease** (or **+ New lease** on a unit or tenant page, which pre-fills it). Pick the unit,
   tick the tenants (choose one as *primary*), and enter the start date, optional end date (blank = rolling), rent,
   frequency (monthly / weekly), due day and deposit.
2. A new lease is a **draft**: nothing is charged, and it can still be edited.
3. **Activate** it. The unit becomes *occupied*, its tenants become *active*, and rent charges are created
   for every due date from the start date up to today. A unit can only have one active lease.
4. Once active the terms are locked. To change them, end the lease and create a new one.
5. **End lease** (with the *terminated early* tick box if relevant). The unit goes back to *vacant*, tenants with no other
   active lease become *former*, and charges after the end date are removed.

### 4.6 Rent and payments
- The lease page shows **Balance owed**, a **Record a payment** form and the **Rent statement**:
  every charge and payment in date order with a running balance.
- **Rent** (top nav) lists everyone in arrears, with the amount owed, the oldest unpaid due date and days overdue.
  Payments are applied to the oldest charges first.
- **Generate due rent charges** (on the Rent page) creates any charges that have fallen due since the last run.
  It's safe to click as often as you like, because it never creates a duplicate. To run it daily without a person,
  schedule `python -m app.cli generate-rent` with Windows Task Scheduler.

### 4.7 Maintenance
- **Maintenance** opens a **board**: one column per status. Red-edged cards are overdue. **List view** shows a sortable table
  including closed and cancelled requests. You can filter by priority, category, property, text, or *overdue only*.
- **+ Log request**: unit, who reported it, title, category, priority, and optionally a contractor and cost.
- **SLA targets by priority:** emergency 24h, high 72h, medium 7 days (168h), low 14 days (336h). A request is
  *overdue* if it's still open past its deadline, or was resolved after it.
- On a request page, **Move to…** offers only the moves the workflow allows:
  `open → assigned → in progress → resolved → closed`, plus *on hold* and *cancelled*. A resolved job can be
  re-opened to *in progress*. Moving to *assigned* needs a contractor name. Resolving records the time automatically.
- The **Work log** shows every status change and note; add notes at the bottom.

### 4.8 Audit log (admins)
- Every create, update, archive, delete, status change, payment, rent run, import, backup, login, logout and failed login
  is recorded with who did it, when, from which IP, and exactly which fields changed (old → new). Passwords are never shown.
- **Audit** (top nav) lets you filter by record type, user, action and date range. Each record's page also has a **History** panel.
- The log can't be edited or deleted, not even directly in the database (triggers refuse).

### 4.9 Users (admins)
**Users → + New user**: name, email, role and a starting password (8+ characters). Edit a user to change their role,
deactivate them, or set a new password. You can't deactivate yourself or remove the last active admin.

### 4.10 Import, export and backups (Data page)
- **Export:** CSV downloads for tenants, properties, units, leases (with balances), payments and maintenance.
  Most list pages also have an **Export CSV** button. Files open in Excel, LibreOffice or Google Sheets.
- **Import** (managers/admins): download the template for tenants or properties, fill it in and upload it.
  Valid rows are saved and invalid ones are listed with their line number and reason. Tick **Dry run** to check without saving.
  In Excel, save as **CSV UTF-8**.
- **Backup** (admins): **Download backup** gives you a single `.db` file snapshot, and a copy is kept in `data/backups/`.
  To restore, use the command line: `python -m app.cli restore FILE --yes`. It checks the file first and backs up the current database before replacing it.

### 4.11 Admin commands
(Prefix each with `.\.venv\Scripts\python.exe -m` instead of `python -m` if the venv isn't activated.)

| Command | What it does |
|---|---|
| `python -m app.cli migrate` | Applies any new schema migrations (safe to run any time) |
| `python -m app.cli seed` | Loads demo data and demo logins, but only into an empty database |
| `python -m app.cli status` | Shows the schema version and how many rows each table has |
| `python -m app.cli reset --yes` | **Deletes all data**, rebuilds the database and loads demo data |
| `python -m app.cli create-user EMAIL "NAME" ROLE` | Adds a staff user (asks for the password) |
| `python -m app.cli generate-rent` | Creates rent charges that have fallen due (schedule it daily) |
| `python -m app.cli backup [--to FILE]` | Consistent snapshot of the live database (default: `data/backups/`) |
| `python -m app.cli restore FILE --yes` | Verifies a backup, saves the current DB, then restores |
| `python -m app.cli import tenants FILE [--dry-run]` | Imports a CSV (also `properties`) |
| `python -m app.cli export leases --to leases.csv` | Exports a CSV (`tenants`, `properties`, `units`, `leases`, `payments`, `maintenance`) |

### 4.12 Settings
| Environment variable | Default | Meaning |
|---|---|---|
| `HOUSINGCRM_DB_PATH` | `data/housingcrm.db` | Where the SQLite database file is stored |
| `HOUSINGCRM_CURRENCY` | `GBP` | Currency used when displaying money (`GBP`, `USD`, `EUR`, `INR`, ...) |
| `HOUSINGCRM_SECRET_KEY` | generated once into `data/.secret_key` | Signs session cookies. Keep it secret; changing it logs everyone out |
| `HOUSINGCRM_COOKIE_SECURE` | `false` | Set `true` when serving over HTTPS |
| `HOUSINGCRM_SESSION_HOURS` | `12` | How long a login lasts |

### 4.13 JSON API
Everything in the UI is also available as JSON under `/api/...` (tenants, properties, units, leases, payments, rent,
maintenance, reports). Open <http://localhost:8000/docs> while logged in to browse and try every endpoint.
Money is always integer pence (`125000` = £1,250.00).

### 4.14 Demo data
`reset`/`seed` creates 3 properties, 8 units, 8 tenants, 5 active leases with about a year of rent history, and payments that
leave three tenants in arrears (Amara: one month; the Hughes couple: part of a month; Dev: three months on a rolling lease).
It also creates 8 maintenance requests at different stages, some overdue, plus the three demo staff logins.

---

## 5. Build log: how this was created

The important steps, in order. Each entry says *what* was done and *why*.

### Milestone 0: Walking skeleton (2026-11-30)
1. **Picked a free stack** (table above). SQLite + raw SQL was chosen over an ORM on purpose, so every query is visible.
2. **Created a virtual environment** (`.venv`) so project packages don't touch system Python, and pinned exact versions in `requirements.txt`.
3. **Wrote `app/config.py`**: settings come from environment variables, so tests can point at a throwaway database.
4. **Wrote `app/main.py` with an app factory** (`create_app(settings)`). Production uses the default settings, while each test builds its own app on a temp database.
5. **Added `/health`**: it proves the whole chain works (HTTP → FastAPI → DB connection → SQL → JSON).
6. **Added a per-request DB connection** (`app/deps.py`): opened when a request arrives and always closed afterwards.
7. **Set up pytest**, with fixtures in `tests/conftest.py` that give every test a fresh database.

### Milestone 1: Data model & migrations (2026-11-30)
1. **Designed the data model** (ER diagram in [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)) with 10 tables.
2. **Wrote it as `001_initial_schema.sql`**. Money is stored as integer pence, dates as ISO text, and statuses are guarded by `CHECK` constraints.
3. **Put business rules in the database itself**: foreign keys, one active lease per unit (partial unique index), lease end ≥ start,
   no negative money, unique unit labels per building, an append-only audit log (triggers) and automatic `updated_at` (triggers).
4. **Built a migration runner** (`app/db.py`): numbered `.sql` files applied once each, in order, each in a transaction.
5. **Made the app migrate on startup**, and added demo seed data and an admin CLI.

### Milestone 2: Properties, units & tenants (2026-12-01)
1. **Introduced the three layers**: `routes/` (HTTP only) → `services/` (rules, transactions) → `repositories/` (SQL only).
2. **Pydantic schemas** (`schemas.py`) validate every form and JSON body. Blank strings become "not provided", and errors are mapped to friendly per-field messages.
3. **A small error hierarchy** (`errors.py`): services raise `NotFound`/`ValidationFailed`/`Conflict`. One handler turns them into
   JSON for `/api/...` or an HTML page for the UI, so routes stay short.
4. **JSON API + server-rendered UI** sharing the same services. Lists use pagination (`LIMIT/OFFSET` + a `COUNT(*)`) and
   live search with **HTMX** (the page re-requests itself as you type and swaps in just the results table).
5. **POST → redirect → GET** with a one-time "flash" message cookie, so refreshing never re-submits a form.
6. **Archive, don't delete** people. Deleting a property or unit is allowed only while nothing refers to it (`ON DELETE RESTRICT` → friendly 409).
7. **Money helpers** (`money.py`): the only two functions that convert between "1,250.00" and `125000`.

### Milestone 3: Users, login & roles (2026-12-01)
1. **Password hashing with scrypt** and a random salt per user. Verification uses a constant-time compare.
2. **Signed session cookie** (HMAC-SHA256, HttpOnly, SameSite=Lax, 12-hour expiry). It holds a fingerprint of the password hash,
   so changing a password invalidates every old session. There's no session table to clean up.
3. **Roles → permissions table** (`security.py`) and FastAPI dependencies `User`, `Editor` and `Admin`. Protected routers require a login for every route, and
   each mutating route asks for `Editor`, so a missed check is hard to write.
4. **CSRF defence**: SameSite cookies, plus middleware that rejects POSTs whose `Origin`/`Referer` is another site.
5. **User management page + `create-user` CLI**. Rules: can't deactivate yourself, can't remove the last admin.

### Milestone 4: Audit log (2026-12-01)
1. **`services/audit.py`** computes a field-by-field diff (`{"phone": ["old", "new"]}`) and writes it **in the same transaction** as the
   change. If the change rolls back, so does its audit row. Unchanged saves write nothing, and `password_hash` is masked.
2. **The client IP** is captured by middleware into a context variable, so services don't need the request object.
3. **Logins, logouts and failed logins** are audited. Failed logins drive the brute-force lockout (5 in 15 minutes) with a `json_extract` query.
4. **History panel** on every detail page, and an admin **Audit** page with filters.

### Milestone 5: Leases & rent (2026-12-01)
1. **Lease state machine**: draft → active → ended/terminated. Each transition updates the unit and tenant statuses in one transaction and audits all of it.
2. **Rent generator**: a pure function `due_dates()` (easy to test) plus `INSERT OR IGNORE` against `UNIQUE(lease_id, due_date, description)`.
   Running it twice can never double-charge, so it's safe to schedule.
3. **Ledger, not a balance column**: balance = Σcharges − Σpayments. The **statement** uses a SQL window function
   (`SUM(...) OVER (ORDER BY date)`) for the running balance.
4. **Arrears** apply payments to the oldest charges first (FIFO) with a CTE, giving "oldest unpaid date" and "days overdue".
5. **Fix found while testing:** the base repository helper turned named SQL parameters (`:as_of`) into a tuple of their *names*. It now passes dicts through.
6. **API validation errors** now share one JSON shape (`{"detail", "errors": {field: message}}`) whether they come from FastAPI or a service.

### Milestone 6: Maintenance (2026-12-01)
1. **Workflow as an explicit transition table** (`services/maintenance.py → TRANSITIONS`). Any other move is refused with a message listing the allowed ones.
2. **`resolved_at` is set automatically** on resolve and cleared on re-open, so time-to-resolve stays honest.
3. **SLA deadlines computed in SQL** from the priority (`datetime(reported_at, '+24 hours')`). Nothing is stored, so nothing goes stale. "Overdue" covers both still-open past deadline and resolved late.
4. **Migration `002_maintenance_notes.sql`**: a work-log thread. Status changes write a note automatically. This is the first time the schema changed after launch, using the runner from M1.
5. **Kanban board + list views**, filters, and maintenance on unit pages.

### Milestone 7: Reporting dashboard (2026-12-01)
1. **`repositories/reports.py`**: every KPI is one SQL aggregate (`SUM`, `COUNT`, `AVG`, `CASE`, `GROUP BY`, a recursive CTE for the 12-month series). Every query takes an optional property filter.
2. **One `summary()` service** feeds both the HTML dashboard and `/api/reports/summary`, so they can never disagree.
3. **Chart.js** draws the charts in the browser from JSON embedded in the page. If the CDN is blocked, the KPIs and tables still work.
4. `/` now opens the dashboard.

### Milestone 8: Import/export, backups & v1.0 (2026-12-01)
1. **CSV import** reuses the same Pydantic models and service functions as the forms, so imports get identical validation and audit rows.
   Each row is its own transaction: good rows save, bad rows are reported by line. There's a dry-run mode, plus a 2 MB and 5,000-row cap.
2. **CSV export** for every record type, with **formula-injection protection** (cells starting with `= + - @` get a leading `'`), and a UTF-8 BOM so Excel shows accents correctly.
3. **Backups with SQLite's backup API**: consistent even while the app runs. Restores verify the file first (integrity check + schema version) and save the current DB before overwriting it.
4. **Operations**: one log line per request (method, path, status, ms, user), and a friendly 500 page with a short reference that matches the logged traceback.
5. **CLI additions:** `backup`, `restore`, `import`, `export`, `generate-rent`. Version bumped to **1.0.0**.
6. **Tests:** 145 passing across the nine test files.
