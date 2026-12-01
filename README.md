# HousingCRM

A tenancy and property management CRM built from scratch, so you can see how a CRM works underneath.
It covers tenant records, properties and units, leases and rent tracking, maintenance requests,
an audit log and a reporting dashboard.

> **Current version:** 0.1.0 · **Milestones done:** M0, M1 (see [MILESTONES.md](MILESTONES.md))
> **Concepts explained:** [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)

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
| UI *(from M2)* | **Jinja2** templates + **HTMX** + **Pico.css** | Server-rendered pages with no JS build step |
| Charts *(from M7)* | **Chart.js** | Free charting library for the dashboard |
| Passwords *(from M3)* | Python's built-in **hashlib.scrypt** | Industry-standard password hashing with no extra dependency |
| Tests | **pytest** + **httpx** (FastAPI TestClient) | Every milestone ships with automated tests |
| Version control | **Git** | Track each milestone as commits |
| Editor | **VS Code** (optional) | Any editor works |

---

## 2. Project structure

```
CRM/
├── app/
│   ├── main.py            # FastAPI app: creates the app, defines routes
│   ├── config.py          # settings read from environment variables
│   ├── db.py              # DB connections + migration runner
│   ├── deps.py            # per-request dependencies (DB connection)
│   ├── seed.py            # demo data
│   ├── cli.py             # admin commands: migrate / seed / status / reset
│   └── migrations/
│       └── 001_initial_schema.sql   # the whole data model, commented
├── tests/                 # pytest suite, one file per milestone area
├── docs/HOW_IT_WORKS.md   # "how a CRM works underneath": concept notes
├── data/                  # the SQLite database lives here (git-ignored)
├── MILESTONES.md          # roadmap + acceptance tests per milestone
├── requirements.txt
└── pyproject.toml         # pytest config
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

**Create the database with demo data**
```powershell
.\.venv\Scripts\python.exe -m app.cli reset --yes
```

**Start the server** (auto-reloads when you edit code)
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```
Then open <http://localhost:8000>. Press `Ctrl+C` to stop.

**Run the tests**
```powershell
.\.venv\Scripts\python.exe -m pytest
```

---

## 4. User guide

*This section grows with every milestone.*

### 4.1 What works today (v0.1.0)

| Where | What you can do |
|---|---|
| <http://localhost:8000> | Landing page confirming the server is running |
| <http://localhost:8000/health> | JSON health check: app version and database schema version |
| <http://localhost:8000/docs> | Interactive API explorer (Swagger UI). Every endpoint added later appears here and can be tried in the browser |

### 4.2 Admin commands

| Command | What it does |
|---|---|
| `python -m app.cli migrate` | Applies any new schema migrations (safe to run any time) |
| `python -m app.cli seed` | Loads demo data, but only into an empty database |
| `python -m app.cli status` | Shows the schema version and how many rows each table has |
| `python -m app.cli reset --yes` | **Deletes all data**, rebuilds the database and loads demo data |

(Prefix each with `.\.venv\Scripts\python.exe -m` instead of `python -m` if the venv isn't activated.)

### 4.3 Settings

| Environment variable | Default | Meaning |
|---|---|---|
| `HOUSINGCRM_DB_PATH` | `data/housingcrm.db` | Where the SQLite database file is stored |
| `HOUSINGCRM_CURRENCY` | `GBP` | Currency code used when displaying money |

### 4.4 Demo data

`reset`/`seed` creates 3 properties, 8 units, 8 tenants (active, prospect and former), 5 active leases
(one shared by a couple, one rolling with no end date) and 5 maintenance requests at different priorities and statuses.

### 4.5 Coming next
Properties, units and tenants screens (M2) → login and roles (M3) → audit log (M4) → leases and rent (M5)
→ maintenance workflow (M6) → dashboard (M7) → import/export and backups (M8).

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
1. **Designed the data model** (ER diagram in [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)) with 10 tables: users, properties, units, tenants, leases, lease_tenants, rent_charges, payments, maintenance_requests, audit_log.
2. **Wrote it as `001_initial_schema.sql`**, a migration file. Money is stored as integer pence, dates as ISO text, and statuses are guarded by `CHECK` constraints.
3. **Put business rules in the database itself**, so no future bug can break them:
   foreign keys (`PRAGMA foreign_keys = ON`, which SQLite leaves off by default), one active lease per unit
   (partial unique index), lease end ≥ start, no negative money, unique unit labels per building,
   an append-only audit log (triggers block UPDATE/DELETE), and automatic `updated_at` stamps (triggers).
4. **Built a migration runner** (`app/db.py`). It applies numbered `.sql` files once each and in order, each inside a transaction with rollback on failure. Progress is tracked in `schema_migrations`.
5. **Made the app migrate on startup**, so the database is always at the latest schema.
6. **Added demo seed data and an admin CLI** (`migrate`, `seed`, `status`, `reset`).
7. **Tests:** 19 passing, covering the migration runner (idempotent, rollback, bad filenames), every DB-level business rule, and seeding.
