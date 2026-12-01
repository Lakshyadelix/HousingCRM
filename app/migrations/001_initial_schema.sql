-- =============================================================================
-- 001_initial_schema.sql — the core data model of HousingCRM
-- =============================================================================
-- Conventions used in every table:
--   * id INTEGER PRIMARY KEY   -> SQLite's fast built-in rowid; auto-assigned.
--   * money is INTEGER "minor units" (pence/cents). Never floats: 0.1 + 0.2 != 0.3.
--   * dates are ISO-8601 TEXT ('2026-11-30') so they sort and compare correctly.
--   * timestamps are UTC with milliseconds ('2026-11-30T09:15:00.123Z').
--   * status/enum columns are guarded by CHECK so invalid values can't get in.
--   * ON DELETE RESTRICT on business records: you can't delete a property that
--     still has units, or a lease that has payments. History is kept, not erased.
-- =============================================================================

-- ---------------------------------------------------------------------------
-- USERS — staff who log in to the CRM (used from Milestone 3).
-- Users are deactivated (is_active = 0), never deleted, because the audit log
-- points at them.
-- ---------------------------------------------------------------------------
CREATE TABLE users (
    id            INTEGER PRIMARY KEY,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    full_name     TEXT    NOT NULL,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'viewer'
                          CHECK (role IN ('admin', 'manager', 'viewer')),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- ---------------------------------------------------------------------------
-- PROPERTIES — a building or house the business manages.
-- ---------------------------------------------------------------------------
CREATE TABLE properties (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    address_line1 TEXT NOT NULL,
    address_line2 TEXT,
    city          TEXT NOT NULL,
    postcode      TEXT NOT NULL,
    property_type TEXT NOT NULL DEFAULT 'apartment_block'
                       CHECK (property_type IN ('house', 'apartment_block', 'hmo', 'commercial', 'other')),
    notes         TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- ---------------------------------------------------------------------------
-- UNITS — the lettable thing inside a property (a flat, a room, the whole house).
-- One property HAS MANY units (one-to-many).
-- ---------------------------------------------------------------------------
CREATE TABLE units (
    id                INTEGER PRIMARY KEY,
    property_id       INTEGER NOT NULL REFERENCES properties(id) ON DELETE RESTRICT,
    label             TEXT    NOT NULL,                 -- e.g. 'Flat 2B'
    bedrooms          INTEGER NOT NULL DEFAULT 1 CHECK (bedrooms >= 0),
    market_rent_minor INTEGER NOT NULL DEFAULT 0 CHECK (market_rent_minor >= 0),
    status            TEXT    NOT NULL DEFAULT 'vacant'
                              CHECK (status IN ('vacant', 'occupied', 'unavailable')),
    created_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (property_id, label)                         -- no two 'Flat 1's in one building
);
CREATE INDEX idx_units_property ON units(property_id);

-- ---------------------------------------------------------------------------
-- TENANTS — the "contacts" of this CRM.
-- ---------------------------------------------------------------------------
CREATE TABLE tenants (
    id                INTEGER PRIMARY KEY,
    first_name        TEXT NOT NULL,
    last_name         TEXT NOT NULL,
    email             TEXT COLLATE NOCASE,
    phone             TEXT,
    date_of_birth     TEXT,
    emergency_contact TEXT,
    status            TEXT NOT NULL DEFAULT 'prospect'
                           CHECK (status IN ('prospect', 'active', 'former')),
    notes             TEXT,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_tenants_name ON tenants(last_name, first_name);
-- Partial unique index: emails must be unique, but many tenants may have no email.
CREATE UNIQUE INDEX idx_tenants_email ON tenants(email) WHERE email IS NOT NULL;

-- ---------------------------------------------------------------------------
-- LEASES — the contract that puts tenant(s) into a unit for a rent.
-- ---------------------------------------------------------------------------
CREATE TABLE leases (
    id             INTEGER PRIMARY KEY,
    unit_id        INTEGER NOT NULL REFERENCES units(id) ON DELETE RESTRICT,
    start_date     TEXT    NOT NULL,
    end_date       TEXT,                                -- NULL = rolling / periodic
    rent_minor     INTEGER NOT NULL CHECK (rent_minor > 0),
    rent_frequency TEXT    NOT NULL DEFAULT 'monthly'
                           CHECK (rent_frequency IN ('weekly', 'monthly')),
    rent_due_day   INTEGER NOT NULL DEFAULT 1 CHECK (rent_due_day BETWEEN 1 AND 28),
    deposit_minor  INTEGER NOT NULL DEFAULT 0 CHECK (deposit_minor >= 0),
    status         TEXT    NOT NULL DEFAULT 'draft'
                           CHECK (status IN ('draft', 'active', 'ended', 'terminated')),
    created_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (end_date IS NULL OR end_date >= start_date)
);
CREATE INDEX idx_leases_unit ON leases(unit_id);
-- Business rule enforced by the database itself: a unit can have only ONE active lease.
CREATE UNIQUE INDEX idx_leases_one_active_per_unit ON leases(unit_id) WHERE status = 'active';

-- ---------------------------------------------------------------------------
-- LEASE_TENANTS — join table. A lease can have several tenants (a couple, house
-- sharers) and a tenant can have several leases over time: MANY-TO-MANY.
-- ---------------------------------------------------------------------------
CREATE TABLE lease_tenants (
    lease_id   INTEGER NOT NULL REFERENCES leases(id)  ON DELETE CASCADE,
    tenant_id  INTEGER NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    PRIMARY KEY (lease_id, tenant_id)
);
CREATE INDEX idx_lease_tenants_tenant ON lease_tenants(tenant_id);

-- ---------------------------------------------------------------------------
-- RENT LEDGER — money owed (charges) and money received (payments).
-- We never store a "balance" column; the balance is always CALCULATED as
-- SUM(charges) - SUM(payments). That way it can never drift out of sync.
-- ---------------------------------------------------------------------------
CREATE TABLE rent_charges (
    id           INTEGER PRIMARY KEY,
    lease_id     INTEGER NOT NULL REFERENCES leases(id) ON DELETE RESTRICT,
    due_date     TEXT    NOT NULL,
    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
    description  TEXT    NOT NULL DEFAULT 'Rent',
    created_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (lease_id, due_date, description)            -- re-running the generator can't double-charge
);
CREATE INDEX idx_rent_charges_lease ON rent_charges(lease_id, due_date);

CREATE TABLE payments (
    id           INTEGER PRIMARY KEY,
    lease_id     INTEGER NOT NULL REFERENCES leases(id) ON DELETE RESTRICT,
    paid_on      TEXT    NOT NULL,
    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
    method       TEXT    NOT NULL DEFAULT 'bank_transfer'
                         CHECK (method IN ('bank_transfer', 'card', 'cash', 'cheque', 'other')),
    reference    TEXT,
    recorded_by  INTEGER REFERENCES users(id),
    created_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_payments_lease ON payments(lease_id, paid_on);

-- ---------------------------------------------------------------------------
-- MAINTENANCE REQUESTS — repair jobs. `status` is a workflow (state machine)
-- whose allowed transitions are enforced in code from Milestone 6.
-- ---------------------------------------------------------------------------
CREATE TABLE maintenance_requests (
    id                    INTEGER PRIMARY KEY,
    unit_id               INTEGER NOT NULL REFERENCES units(id) ON DELETE RESTRICT,
    reported_by_tenant_id INTEGER REFERENCES tenants(id) ON DELETE SET NULL,
    title                 TEXT    NOT NULL,
    description           TEXT,
    category              TEXT    NOT NULL DEFAULT 'general'
                                  CHECK (category IN ('plumbing', 'electrical', 'heating', 'appliance',
                                                      'structural', 'pest', 'general')),
    priority              TEXT    NOT NULL DEFAULT 'medium'
                                  CHECK (priority IN ('low', 'medium', 'high', 'emergency')),
    status                TEXT    NOT NULL DEFAULT 'open'
                                  CHECK (status IN ('open', 'assigned', 'in_progress', 'on_hold',
                                                    'resolved', 'closed', 'cancelled')),
    assigned_to           TEXT,                         -- contractor / staff name
    reported_at           TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at           TEXT,
    cost_minor            INTEGER CHECK (cost_minor IS NULL OR cost_minor >= 0),
    created_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_maintenance_status ON maintenance_requests(status, priority);
CREATE INDEX idx_maintenance_unit   ON maintenance_requests(unit_id);

-- ---------------------------------------------------------------------------
-- AUDIT LOG — who changed what, when (written automatically from Milestone 4).
-- `changes` holds JSON like {"status": ["prospect", "active"]}.
-- ---------------------------------------------------------------------------
CREATE TABLE audit_log (
    id          INTEGER PRIMARY KEY,
    occurred_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    user_id     INTEGER REFERENCES users(id),
    action      TEXT    NOT NULL,                       -- create | update | delete | login | ...
    entity_type TEXT    NOT NULL,                       -- tenant | lease | payment | ...
    entity_id   INTEGER,
    changes     TEXT    CHECK (changes IS NULL OR json_valid(changes)),
    ip_address  TEXT
);
CREATE INDEX idx_audit_entity ON audit_log(entity_type, entity_id);
CREATE INDEX idx_audit_time   ON audit_log(occurred_at);

-- The audit log is APPEND-ONLY. Even a bug (or a curious admin with a SQL shell)
-- can't quietly rewrite history: the database itself refuses.
CREATE TRIGGER trg_audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER trg_audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

-- ---------------------------------------------------------------------------
-- updated_at maintenance: whenever a row changes, stamp the time automatically.
-- (The WHEN clause lets code set updated_at explicitly if it ever needs to.)
-- ---------------------------------------------------------------------------
CREATE TRIGGER trg_users_updated_at AFTER UPDATE ON users
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE users SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_properties_updated_at AFTER UPDATE ON properties
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE properties SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_units_updated_at AFTER UPDATE ON units
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE units SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_tenants_updated_at AFTER UPDATE ON tenants
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE tenants SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_leases_updated_at AFTER UPDATE ON leases
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE leases SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_maintenance_updated_at AFTER UPDATE ON maintenance_requests
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE maintenance_requests SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;
