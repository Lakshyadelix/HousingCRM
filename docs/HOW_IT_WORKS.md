# How a CRM works underneath

Notes that explain the *ideas* behind each part of HousingCRM. One section per milestone (M0 to M8).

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
| Route | Reads the request, calls the service, formats the response | `app/routes/api/` (JSON) and `app/routes/web/` (HTML) |
| Service | Business rules: "a unit can't have two active leases", "write an audit entry" | `app/services/` |
| Repository | The only place SQL lives | `app/repositories/` |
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

## 5. CRUD, validation & the service layer (M2)

**CRUD** (Create, Read, Update, Delete) is most of what any CRM screen does. Following one "save tenant" request end to end:

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as Route (routes/web/tenants.py)
    participant V as Schema (schemas.TenantIn)
    participant S as Service (services/tenants.py)
    participant Q as Repository (repositories/tenants.py)
    participant D as SQLite
    B->>R: POST /tenants/5/edit (form fields)
    R->>V: parse(TenantIn, form)
    V-->>R: clean object, or per-field errors → form re-shown (422)
    R->>S: update_tenant(conn, 5, data, actor=user)
    S->>Q: get(5) (the "before" snapshot)
    S->>D: BEGIN
    S->>Q: update(5, data)
    S->>Q: audit row with the diff
    S->>D: COMMIT (or ROLLBACK on any error)
    R-->>B: 303 redirect → GET /tenants/5 + "Tenant updated." flash
```

| Idea | Where | Why |
|---|---|---|
| **Validate at the edge** | `schemas.py` | Bad input is rejected with a clear message *before* any SQL runs. The database constraints are the second line of defence |
| **One transaction per business action** | `with conn:` in each service | "Update + audit row" is all-or-nothing |
| **Errors as types** | `errors.py` | Services raise `NotFound`/`Conflict`; one handler decides JSON vs HTML, so routes stay three lines long |
| **Translate DB errors** | `services/common.py` | A `UNIQUE` violation becomes "Another tenant already uses this email", attached to the email field |
| **POST-redirect-GET** | `web.redirect()` | Pressing F5 after saving never re-submits the form |
| **Pagination** | `repositories/base.paginate()` | `LIMIT ? OFFSET ?` for the page, plus one `COUNT(*)` for "page 2 of 7" |
| **Safe search** | `base.like()` | User text is escaped (`%`, `_`) and always passed as a `?` parameter, which is what stops SQL injection |
| **Live search** | HTMX `hx-get` + `hx-select="#results"` | The browser re-requests the same page as you type and swaps in only the table. No separate JSON endpoint and no JavaScript to write |

The **JSON API and the HTML UI call the same service functions**. That's why adding the API cost almost nothing, and why the
rules can't differ between them.

---

## 6. Authentication, sessions & permissions (M3)

- **Authentication** = *who are you?* (login). **Authorisation** = *what may you do?* (roles).
- **Passwords are never stored.** We store `scrypt(password, random_salt)`. scrypt is deliberately slow and memory-hungry,
  so guessing billions of passwords from a stolen database is impractical. The salt means two people with the same password get different hashes.
- **Sessions without a session table:** after login the server sends a cookie containing `{user id, expiry, password fingerprint}`
  plus an **HMAC signature** made with a secret key. A user can read the cookie but can't change it without breaking the signature.
  Because a fingerprint of the password hash is included, changing your password makes every old cookie invalid.
- **Cookie flags:** `HttpOnly` (JavaScript can't read it, which limits damage from XSS), `SameSite=Lax` (other sites can't send it with their form posts),
  and `Secure` when served over HTTPS.
- **CSRF** (cross-site request forgery) is an attack where a malicious page submits a form to our site using your logged-in cookie.
  Blocked twice: SameSite cookies, and middleware that refuses POSTs whose `Origin` header names another site.
- **RBAC** (role-based access control): `security.ROLE_PERMISSIONS` maps role → permissions (`view`, `edit`, `admin`).
  Routes ask for a dependency (`user: Editor`), so the check happens before the route body runs. The templates also hide buttons,
  but that is only cosmetic: the server-side check is what protects the data.
- **Brute-force protection:** 5 failed logins in 15 minutes locks the account. The count comes straight from the audit log.
  Unknown emails still run a dummy hash, so response timing doesn't reveal which emails exist.

---

## 7. Audit trails (M4)

A CRM's audit log answers *"who changed this, when, and what was it before?"*. That matters for disputes, regulators and debugging.

```
audit_log: occurred_at | user_id | action | entity_type | entity_id | changes (JSON)                  | ip
           2026-12-01  | 2       | update | tenant      | 5         | {"phone": ["0770…", "0771…"]}   | 127.0.0.1
```

| Design choice | Why |
|---|---|
| Written by the **service layer**, in the **same transaction** | If the change fails, its audit row disappears too. There's never a log entry for something that didn't happen, and never a change without one |
| Store a **diff**, not the whole row | Shows exactly what changed, and unchanged saves write nothing |
| **Generic** (`entity_type` + `entity_id`) | One table serves tenants, leases, maintenance, users... and every detail page's History panel is one query |
| **Append-only triggers** | Even with direct SQL access, rows can't be edited or deleted |
| **Secrets masked** | `password_hash` changes are recorded as `••• (changed)`, so the log never leaks credentials |
| **IP via a context variable** | Middleware stores the caller's IP once per request, so services don't need to know about HTTP |

Database triggers could also write audit rows, but they don't know *which user* made the change. Doing it in the service layer keeps that context.

---

## 8. Ledgers & scheduled charges (M5)

Rent tracking is a small **double-entry-style ledger**:

| Table | Meaning | Sign |
|---|---|---|
| `rent_charges` | money the tenant owes (a debit) | + |
| `payments` | money received (a credit) | − |

**Balance = Σ charges − Σ payments**, calculated every time and never stored, so it can't drift.

**The statement** merges both tables and adds a running total with a *window function*:
```sql
SELECT entry_date, description, debit, credit,
       SUM(debit - credit) OVER (ORDER BY entry_date ROWS UNBOUNDED PRECEDING) AS balance
FROM (charges UNION ALL payments)
```

**Scheduled charges must be idempotent.** The generator works out every due date from the lease start to today and inserts each one with
`INSERT OR IGNORE`. A `UNIQUE (lease_id, due_date, description)` constraint means a date that already has a charge is skipped.
So it can run every night, twice by accident, or after a week's downtime, and it always ends in the right state. This is a core idea for any job that runs on a timer.

**Arrears with FIFO allocation:** payments pay off the *oldest* charges first. A CTE computes a cumulative total of charges per lease;
a charge is unpaid by however much that running total exceeds everything paid. That gives "oldest unpaid due date" and "days overdue" in one query.

**The lease is a state machine too:** `draft → active → ended | terminated`. Each transition also updates linked records
(unit *occupied/vacant*, tenants *active/former*) **in the same transaction**, so the data never says a unit is vacant while it has an active lease.

---

## 9. Workflows as state machines (M6)

Maintenance tickets, sales deals, support cases: most CRM records move through **stages**. Writing the allowed moves down as data makes the workflow explicit:

```mermaid
stateDiagram-v2
    [*] --> open
    open --> assigned
    open --> in_progress
    open --> on_hold
    open --> resolved
    assigned --> in_progress
    assigned --> on_hold
    assigned --> open
    assigned --> resolved
    in_progress --> on_hold
    in_progress --> resolved
    on_hold --> assigned
    on_hold --> in_progress
    resolved --> closed
    resolved --> in_progress : re-opened
    open --> cancelled
    assigned --> cancelled
    in_progress --> cancelled
    on_hold --> cancelled
    closed --> [*]
    cancelled --> [*]
```

- The table lives in one dict (`TRANSITIONS`). The UI offers only valid next steps, and the service refuses anything else (409 with the allowed list).
- **Side effects belong to transitions:** entering *resolved* stamps `resolved_at`, re-opening clears it, and *assigned* requires a contractor.
- **SLAs (service-level agreements)**: a deadline per priority. The deadline is *derived* in SQL (`datetime(reported_at, '+72 hours')`),
  not stored, so changing a request's priority instantly moves its deadline.
- **A work log** (`maintenance_notes`, added by migration 002) records each step in human words. The audit log records the same events in field-diff form for compliance.

---

## 10. Reporting with SQL aggregation (M7)

Dashboards are just `GROUP BY` queries with nice presentation. Every KPI is one query, and no Python loops over rows:

| KPI | SQL idea |
|---|---|
| Occupancy | `SUM(status = 'occupied')`: in SQLite a comparison is 1 or 0, so `SUM` counts matches |
| Rent roll | `SUM(CASE frequency WHEN 'weekly' THEN rent*52/12 ELSE rent END)` |
| Collection rate | payments ÷ charges in the last 90 days (`date(:as_of, '-90 days')`) |
| Arrears aging | the FIFO "unpaid" CTE from M5, bucketed with `CASE WHEN days <= 30 ...` and `GROUP BY bucket` |
| 12-month chart | a **recursive CTE** generates the 12 month labels, so months with no activity still show as 0 |
| Avg resolution | `AVG((julianday(resolved_at) - julianday(reported_at)) * 24)` |

- **Compute on read:** at this scale SQLite answers all of these in milliseconds, and the numbers can never be stale.
  (Big CRMs pre-aggregate into summary tables or a data warehouse when that stops being true.)
- **One summary function** feeds the HTML page and `/api/reports/summary`, so there is one source of truth.
- **The property filter** is a single optional `AND u.property_id = :property_id` appended to every query.
- **Charts are drawn in the browser:** the server embeds the numbers as JSON, and Chart.js draws them.

---

## 11. Operations: import/export & backups (M8)

- **Import through the front door:** each CSV row goes through the same Pydantic model and service function as the web form, so it gets the same validation,
  the same audit rows and the same duplicate checks. Each row is its own transaction, so one bad row doesn't sink the file.
  The error report gives the *line number*, because that's what a person fixing the spreadsheet needs.
- **Dry runs** validate everything and save nothing: a cheap, safe preview. They also check for duplicate emails (already in the database, or repeated in the file), so the preview matches what a real import would do.
- **CSV injection:** spreadsheet apps execute cells that start with `=`, `+`, `-` or `@`. Exports prefix those with `'`, so a malicious "name" can't run as a formula on a colleague's PC.
- **Backups:** copying a live database file can capture a half-written state. SQLite's **online backup API** copies a consistent
  snapshot page by page while the app keeps working. **A backup you've never restored isn't a backup**: the restore command
  verifies the file (`PRAGMA integrity_check` + it must have a schema version) and saves the current database before overwriting anything.
- **Logging:** one line per request (method, path, status, duration, user) answers "what happened at 14:03?".
  Unexpected errors log a full traceback with a short **reference code**. The user sees only the code, so they can report it and you can find the exact log entry, while internals stay private.
- **Exit codes:** CLI commands return non-zero on failure, so a scheduled task (for example nightly `backup` + `generate-rent`) can alert you when something goes wrong.
