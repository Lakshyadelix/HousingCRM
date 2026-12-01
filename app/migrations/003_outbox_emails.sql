-- Milestone 10: email reminders via a "transactional outbox".
--
-- Jobs never talk to the mail server directly. They INSERT a row here (in the same
-- transaction as whatever caused it), and a separate delivery step sends queued rows.
-- * dedupe_key is UNIQUE, so re-running a reminder job can never email someone twice:
--   INSERT OR IGNORE silently skips anything already queued (same idea as rent charges).
-- * If the mail server is down, rows stay 'failed' with the error and are retried later.
-- * The table doubles as the "sent mail" log you can show on a lease or repair.

CREATE TABLE outbox_emails (
    id          INTEGER PRIMARY KEY,
    kind        TEXT    NOT NULL,             -- rent_arrears, maintenance_overdue, portal_invite, ...
    dedupe_key  TEXT    NOT NULL UNIQUE,
    to_address  TEXT    NOT NULL,
    subject     TEXT    NOT NULL,
    body        TEXT    NOT NULL,
    entity_type TEXT,
    entity_id   INTEGER,
    status      TEXT    NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sent', 'failed')),
    attempts    INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT,
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    sent_at     TEXT
);
CREATE INDEX idx_outbox_status ON outbox_emails(status, created_at);
CREATE INDEX idx_outbox_entity ON outbox_emails(entity_type, entity_id);
