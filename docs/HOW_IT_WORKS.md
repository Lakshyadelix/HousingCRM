# How a CRM works underneath

Notes that explain the *ideas* behind each part of HousingCRM. A new section is added with each milestone.

At its core, a CRM is **a database of business records + rules about how they may change + screens to
view and change them + a history of who changed what + reports that summarise it all.**
Salesforce, HubSpot and property-management systems all follow this shape at a much larger scale.

---

## 1. The layers (M0)

```mermaid
flowchart LR
    B[Browser] -- HTTP request --> U[Uvicorn<br/>web server]
    U --> F[FastAPI router<br/>picks the route]
    F --> R[Route function<br/>HTTP in/out]
    R --> S[Service<br/>business rules]
    S --> Q[Repository<br/>SQL queries]
    Q --> D[(SQLite<br/>database file)]
```

| Layer | Job | In HousingCRM |
|---|---|---|
| Web server | Accepts network connections and speaks HTTP | Uvicorn |
| Router | Maps `GET /tenants/5` to a Python function | FastAPI |
| Route | Reads the request, calls the service, formats the response | `app/main.py` (later `app/routes/`) |
| Service | Business rules: "a unit can't have two active leases", "write an audit entry" | `app/services/` (from M2) |
| Repository | The only place SQL lives | `app/repositories/` (from M2) |
| Database | Stores data durably and enforces the hardest rules | SQLite, `app/migrations/*.sql` |

**Why layers?** Each one can change without breaking the others. You could swap SQLite for PostgreSQL
(by touching only repositories) or add a mobile API (only new routes), and the business rules stay in one place.

**Dependency injection:** routes declare `conn: DB`, and FastAPI calls `get_db()` to open a connection
before the route runs and close it afterwards. Tests use the same mechanism to point the app at a temporary database.

---

## 2. The data model (M1)

Every CRM starts with **entities** (the nouns of the business) and the **relationships** between them.

```mermaid
erDiagram
    PROPERTIES ||--o{ UNITS : contains
    UNITS ||--o{ LEASES : "let via"
    LEASES ||--|{ LEASE_TENANTS : has
    TENANTS ||--o{ LEASE_TENANTS : signs
    LEASES ||--o{ RENT_CHARGES : "bills"
    LEASES ||--o{ PAYMENTS : "receives"
    UNITS ||--o{ MAINTENANCE_REQUESTS : "needs"
    TENANTS |o--o{ MAINTENANCE_REQUESTS : reports
    USERS |o--o{ AUDIT_LOG : "performed"
    USERS |o--o{ PAYMENTS : recorded
```

### Relationship types you'll meet in every CRM
- **One-to-many:** a property has many units. Each unit stores a `property_id`, called a *foreign key*.
- **Many-to-many:** a lease can have several tenants, and a tenant can have several leases over the years.
  This needs a **join table** (`lease_tenants`) with one row per pairing, and it can carry extra facts (`is_primary`).
- **Optional:** a maintenance request *may* have a reporting tenant (`reported_by_tenant_id` can be NULL).

### Design decisions and why
| Decision | Reason |
|---|---|
| Money as **integer pence** (`rent_minor = 125000`) | Floats can't represent 0.10 exactly, and rounding errors in a ledger are unacceptable |
| Dates as **ISO text** (`2026-11-30`) | Sorts and compares correctly as plain text; SQLite has no native date type |
| **No `balance` column**; balance = Σcharges − Σpayments | A stored total can drift out of sync, while a calculated one never does. This is the *ledger* pattern used in accounting |
| `ON DELETE RESTRICT` on business records | You must not be able to delete a lease that has payments. CRMs **archive** rather than delete |
| Status columns + `CHECK (status IN (...))` | The database rejects typos like `'actve'` no matter which code wrote them |

### Constraints: rules the database enforces itself
Code has bugs, and scripts and admins bypass the app. Rules that must *never* break belong in the database:

| Rule | How |
|---|---|
| A unit must belong to a real property | `REFERENCES properties(id)` + `PRAGMA foreign_keys = ON` |
| Only one active lease per unit | Partial unique index: `UNIQUE (unit_id) WHERE status = 'active'` |
| Lease can't end before it starts | Table `CHECK (end_date IS NULL OR end_date >= start_date)` |
| Tenant emails unique, but optional | Partial unique index `WHERE email IS NOT NULL`, compared case-insensitively |
| Audit history can't be rewritten | `BEFORE UPDATE/DELETE` triggers that `RAISE(ABORT)` |
| `updated_at` always correct | `AFTER UPDATE` triggers stamp the time |

Softer rules ("you can only close a maintenance job that is resolved") live in the **service layer**,
because they need context and good error messages.

### Indexes
An index is a sorted lookup structure, like the index at the back of a book. We index the columns we search
or join on (`units.property_id`, `tenants(last_name, first_name)`, `maintenance_requests(status, priority)`),
so lookups stay fast as the data grows. Without an index the database must scan every row.

---

## 3. Migrations: changing the schema safely (M1)

A real CRM's database changes for years after launch. You can't just drop and recreate it, because it holds real data.

**How our runner works** (`app/db.py → migrate()`):
1. Make sure a bookkeeping table `schema_migrations(version, name, applied_at)` exists.
2. List `app/migrations/NNN_description.sql` files in number order.
3. For each file whose version isn't recorded yet, run `BEGIN; <file>; INSERT INTO schema_migrations ...; COMMIT;`
4. If anything fails, `ROLLBACK`: the database is exactly as it was before that file.

Rules of the road:
- **Never edit a migration that has already run** somewhere. Add a new one (`002_...sql`) instead.
- Migrations run automatically at app startup, so code and schema can't drift apart.
- This is what Alembic (Python), Flyway (Java), Rails and Django migrations do, with more features on top.

---

## 4. Transactions (M1)
A **transaction** groups several writes into one all-or-nothing unit. Seeding demo data, applying a
migration and (later) "record a payment + write its audit entry" each run in one transaction.
If any step fails, none of it is saved. This is the "A" (Atomicity) in ACID.

---

<!-- Sections added as milestones complete:
## 5. CRUD, validation & the service layer (M2)
## 6. Authentication, sessions & permissions (M3)
## 7. Audit trails (M4)
## 8. Ledgers & scheduled charges (M5)
## 9. Workflows as state machines (M6)
## 10. Reporting with SQL aggregation (M7)
## 11. Operations: import/export & backups (M8)
-->
