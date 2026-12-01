"""Helpers shared by services."""

from __future__ import annotations

import sqlite3

from app.errors import Conflict, ValidationFailed


def integrity_to_error(exc: sqlite3.IntegrityError, unique_messages: dict[str, tuple[str, str]]) -> Exception:
    """Translate a database constraint violation into a friendly domain error.

    `unique_messages` maps a constraint text fragment (e.g. "tenants.email") to
    (form field, message). Anything unrecognised becomes a generic Conflict.
    """
    text = str(exc)
    for fragment, (field, message) in unique_messages.items():
        if fragment in text:
            return ValidationFailed(message, {field: message})
    if "FOREIGN KEY" in text:
        return Conflict("This record is linked to other records, so that change isn't allowed.")
    return Conflict(f"The change conflicts with existing data ({text}).")
