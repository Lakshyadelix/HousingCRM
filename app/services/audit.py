"""The audit trail: who changed what, when, from what value to what value.

How it works:
  1. A service loads the record BEFORE changing it.
  2. It makes the change, then loads the record AFTER.
  3. `record_change()` compares the two dicts field by field and writes one
     audit_log row like {"phone": ["0123", "0456"]}.
  4. All of this happens inside the service's single transaction, so a change
     can never be saved without its audit entry (or vice versa).

The database triggers from M1 make audit_log append-only.
"""

from __future__ import annotations

import json
import sqlite3
from contextvars import ContextVar
from typing import Any

from app.repositories import audit as audit_repo
from app.security import CurrentUser

# Set per request by middleware in main.py, so services don't need to know about HTTP.
current_ip: ContextVar[str | None] = ContextVar("current_ip", default=None)

IGNORED_FIELDS = {"created_at", "updated_at"}
SECRET_FIELDS = {"password_hash"}


def diff(before: dict | None, after: dict | None) -> dict[str, list[Any]]:
    """{'field': [old, new]} for every field that differs. Secrets are masked."""
    before, after = before or {}, after or {}
    changes: dict[str, list[Any]] = {}
    for key in sorted(set(before) | set(after)):
        if key in IGNORED_FIELDS or key == "id":
            continue
        old, new = before.get(key), after.get(key)
        if old != new:
            if key in SECRET_FIELDS:
                old, new = ("•••" if old else None), "••• (changed)"
            changes[key] = [old, new]
    return changes


def record(
    conn: sqlite3.Connection,
    actor: CurrentUser | None,
    action: str,
    entity_type: str,
    entity_id: int | None,
    changes: dict | None = None,
) -> None:
    """Write one audit row. Does NOT commit: it joins the caller's transaction."""
    audit_repo.insert(conn, {
        "user_id": actor.id if actor else None,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "changes": json.dumps(changes, default=str) if changes else None,
        "ip_address": current_ip.get(),
    })


def record_change(conn, actor, action: str, entity_type: str, entity_id: int,
                  before: dict | None, after: dict | None) -> None:
    """Diff before/after and record it — unless nothing actually changed."""
    changes = diff(before, after)
    if changes or action != "update":
        record(conn, actor, action, entity_type, entity_id, changes)
