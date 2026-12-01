-- Milestone 11: files attached to tenants, leases and maintenance requests.
--
-- The FILE lives on disk (data/uploads/<random name>); the DATABASE holds the facts about it.
-- * stored_name is random: the user's file name is never used as a path, so a name like
--   "../../app/main.py" can't overwrite anything, and two "lease.pdf" uploads never collide.
-- * entity_type + entity_id is a "polymorphic" link (like the audit log): one table serves
--   every kind of record, at the cost of no FOREIGN KEY. That's safe here because tenants,
--   leases and maintenance requests are never hard-deleted.
-- * sha256 lets you prove later that a file hasn't been altered since upload.

CREATE TABLE documents (
    id            INTEGER PRIMARY KEY,
    entity_type   TEXT    NOT NULL CHECK (entity_type IN ('tenant', 'lease', 'maintenance')),
    entity_id     INTEGER NOT NULL,
    original_name TEXT    NOT NULL,
    stored_name   TEXT    NOT NULL UNIQUE,
    content_type  TEXT    NOT NULL CHECK (content_type IN ('application/pdf', 'image/png', 'image/jpeg', 'image/webp')),
    size_bytes    INTEGER NOT NULL CHECK (size_bytes > 0),
    sha256        TEXT    NOT NULL,
    uploaded_by   INTEGER REFERENCES users(id),
    uploaded_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_documents_entity ON documents(entity_type, entity_id);
