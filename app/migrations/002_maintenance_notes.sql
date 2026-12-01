-- Milestone 6: a conversation thread on each maintenance request.
-- Status changes write a note automatically, so the thread doubles as a work log
-- that staff can read top-to-bottom ("reported -> assigned to Ace Plumbing -> fixed").

CREATE TABLE maintenance_notes (
    id         INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES maintenance_requests(id) ON DELETE CASCADE,
    user_id    INTEGER REFERENCES users(id),
    body       TEXT    NOT NULL CHECK (length(trim(body)) > 0),
    created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_maintenance_notes_request ON maintenance_notes(request_id, created_at);

-- The board is filtered by status and priority constantly; index what we filter on.
CREATE INDEX IF NOT EXISTS idx_maintenance_status ON maintenance_requests(status, priority);
