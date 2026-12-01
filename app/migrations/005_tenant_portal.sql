-- Milestone 12: tenant portal.
--
-- 1. Tenants get logins. They live in the same `users` table as staff (one login system,
--    one session cookie, one lockout rule), with role 'tenant' and a link to their tenant record.
--
--    SQLite can't change a CHECK constraint in place, so the table is REBUILT using the
--    official recipe ("making other kinds of table schema changes" in the SQLite docs):
--      create users_new with the new shape -> copy rows -> drop users -> rename users_new.
--    The migration runner switches foreign keys off around this and runs
--    PRAGMA foreign_key_check before committing (see app/db.py), because the other tables
--    that point at users(id) (payments, audit_log, notes, documents) must not trip over the
--    moment when `users` briefly doesn't exist. Ids are copied unchanged, so every one of
--    those references still points at the same person afterwards.
CREATE TABLE users_new (
    id            INTEGER PRIMARY KEY,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    full_name     TEXT    NOT NULL,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'viewer'
                          CHECK (role IN ('admin', 'manager', 'viewer', 'tenant')),
    -- Which tenant record a portal login belongs to. UNIQUE: one login per tenant.
    tenant_id     INTEGER UNIQUE REFERENCES tenants(id),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    -- A tenant login MUST have a tenant record, and a staff login must NOT.
    CHECK ((role = 'tenant') = (tenant_id IS NOT NULL))
);

INSERT INTO users_new (id, email, full_name, password_hash, role, is_active, created_at, updated_at)
SELECT id, email, full_name, password_hash, role, is_active, created_at, updated_at FROM users;

DROP TABLE users;
ALTER TABLE users_new RENAME TO users;

-- Triggers belong to a table, so the old one went with DROP TABLE: recreate it.
CREATE TRIGGER trg_users_updated_at AFTER UPDATE ON users
WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE users SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

-- 2. Work-log notes are internal by default. Staff tick "visible to tenant" to share one;
--    comments a tenant writes in the portal are always visible to them.
--    (ADD COLUMN is one of the few changes SQLite CAN do in place.)
ALTER TABLE maintenance_notes ADD COLUMN visible_to_tenant INTEGER NOT NULL DEFAULT 0
    CHECK (visible_to_tenant IN (0, 1));

-- 3. Invitations. The emailed link carries a random token; only its SHA-256 is stored, so
--    someone who reads the database (or a backup) can't use a pending invite.
CREATE TABLE portal_invites (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT    NOT NULL UNIQUE,
    expires_at TEXT    NOT NULL,
    used_at    TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_portal_invites_user ON portal_invites(user_id);
