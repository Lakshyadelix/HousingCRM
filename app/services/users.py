"""Business actions for staff users: authentication and user management."""

from __future__ import annotations

import sqlite3

from app.errors import Conflict, NotFound, ValidationFailed
from app.repositories import audit as audit_repo
from app.repositories import users as user_repo
from app.schemas import UserCreate, UserUpdate
from app.security import CurrentUser, hash_password, verify_password
from app.services import audit
from app.services.common import integrity_to_error

USER_UNIQUE = {"users.email": ("email", "A user with this email already exists.")}

# Brute-force protection: this many failed logins for one email within the window locks it.
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15

# A real hash of a random string: used so a login for an UNKNOWN email takes as long
# as one for a known email (otherwise response time would reveal which emails exist).
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")


def to_current_user(row: dict) -> CurrentUser:
    return CurrentUser(id=row["id"], email=row["email"], full_name=row["full_name"], role=row["role"],
                       tenant_id=row["tenant_id"])


def authenticate(conn: sqlite3.Connection, email: str, password: str,
                 no_lockout: frozenset[str] = frozenset()) -> CurrentUser:
    """Check credentials. Raises ValidationFailed with a deliberately vague message.
    Every attempt — success or failure — is written to the audit log.
    `no_lockout`: emails exempt from lockout (the public demo's shared accounts, whose passwords
    are published anyway — otherwise any visitor could lock everyone else out)."""
    email = (email or "").strip()
    exempt = email.lower() in no_lockout
    if not exempt and audit_repo.recent_failed_logins(conn, email, LOCKOUT_MINUTES) >= MAX_FAILED_LOGINS:
        raise ValidationFailed(f"Too many failed attempts. Try again in {LOCKOUT_MINUTES} minutes.")

    row = user_repo.get_by_email(conn, email)
    ok = verify_password(password or "", row["password_hash"] if row else _DUMMY_HASH)
    if not row or not ok or not row["is_active"]:
        with conn:
            audit.record(conn, None, "login_failed", "user", row["id"] if row else None, {"email": [None, email]})
        raise ValidationFailed("Invalid email or password.")

    user = to_current_user(row)
    with conn:
        audit.record(conn, user, "login", "user", user.id)
    return user


def record_logout(conn: sqlite3.Connection, actor: CurrentUser | None) -> None:
    if actor:
        with conn:
            audit.record(conn, actor, "logout", "user", actor.id)


def list_users(conn):
    return user_repo.list_all(conn)


def get_user(conn: sqlite3.Connection, user_id: int) -> dict:
    user = user_repo.get_public(conn, user_id)
    if not user:
        raise NotFound(f"User {user_id} not found.")
    return user


def create_user(conn: sqlite3.Connection, data: UserCreate, actor: CurrentUser | None = None) -> dict:
    values = data.model_dump(exclude={"password"})
    values["password_hash"] = hash_password(data.password)
    try:
        with conn:
            user_id = user_repo.create(conn, values)
            audit.record_change(conn, actor, "create", "user", user_id, None, user_repo.get(conn, user_id))
    except sqlite3.IntegrityError as exc:
        raise integrity_to_error(exc, USER_UNIQUE) from None
    return get_user(conn, user_id)


def update_user(conn: sqlite3.Connection, user_id: int, data: UserUpdate, actor: CurrentUser | None = None) -> dict:
    current = get_user(conn, user_id)
    if current["role"] == "tenant":
        raise Conflict("Tenant portal logins are managed from the tenant's page, not here.")
    removing_admin = current["role"] == "admin" and current["is_active"] and (data.role != "admin" or not data.is_active)
    if removing_admin and user_repo.count_active_admins(conn) <= 1:
        raise Conflict("You can't remove the last active admin — the CRM would have nobody to manage users.")
    if actor and actor.id == user_id and not data.is_active:
        raise Conflict("You can't deactivate your own account.")
    with conn:
        user_repo.update(conn, user_id, {"full_name": data.full_name, "role": data.role,
                                         "is_active": 1 if data.is_active else 0})
        audit.record_change(conn, actor, "update", "user", user_id, current, user_repo.get_public(conn, user_id))
    return get_user(conn, user_id)


def set_password(conn: sqlite3.Connection, user_id: int, new_password: str, actor: CurrentUser | None = None) -> None:
    get_user(conn, user_id)
    if len(new_password or "") < 8:
        raise ValidationFailed("Password must be at least 8 characters.",
                               {"new_password": "Password must be at least 8 characters."})
    with conn:
        user_repo.update(conn, user_id, {"password_hash": hash_password(new_password)})
        audit.record(conn, actor, "password_change", "user", user_id)  # never log the password itself


def change_own_password(conn: sqlite3.Connection, actor: CurrentUser, current_password: str, new_password: str) -> None:
    row = user_repo.get(conn, actor.id)
    if not verify_password(current_password, row["password_hash"]):
        raise ValidationFailed("Current password is incorrect.", {"current_password": "Current password is incorrect."})
    set_password(conn, actor.id, new_password, actor)
