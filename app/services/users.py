"""Business actions for staff users: authentication and user management."""

from __future__ import annotations

import sqlite3

from app.errors import Conflict, NotFound, ValidationFailed
from app.repositories import users as user_repo
from app.schemas import UserCreate, UserUpdate
from app.security import CurrentUser, hash_password, verify_password
from app.services.common import integrity_to_error

USER_UNIQUE = {"users.email": ("email", "A user with this email already exists.")}

# A real hash of a random string: used so a login for an UNKNOWN email takes as long
# as one for a known email (otherwise response time would reveal which emails exist).
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")


def to_current_user(row: dict) -> CurrentUser:
    return CurrentUser(id=row["id"], email=row["email"], full_name=row["full_name"], role=row["role"])


def authenticate(conn: sqlite3.Connection, email: str, password: str) -> CurrentUser:
    """Check credentials. Raises ValidationFailed with a deliberately vague message."""
    row = user_repo.get_by_email(conn, (email or "").strip())
    if row is None:
        verify_password(password or "", _DUMMY_HASH)
        raise ValidationFailed("Invalid email or password.")
    if not verify_password(password or "", row["password_hash"]) or not row["is_active"]:
        raise ValidationFailed("Invalid email or password.")
    return to_current_user(row)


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
    except sqlite3.IntegrityError as exc:
        raise integrity_to_error(exc, USER_UNIQUE) from None
    return get_user(conn, user_id)


def update_user(conn: sqlite3.Connection, user_id: int, data: UserUpdate, actor: CurrentUser | None = None) -> dict:
    current = get_user(conn, user_id)
    removing_admin = current["role"] == "admin" and current["is_active"] and (data.role != "admin" or not data.is_active)
    if removing_admin and user_repo.count_active_admins(conn) <= 1:
        raise Conflict("You can't remove the last active admin — the CRM would have nobody to manage users.")
    if actor and actor.id == user_id and not data.is_active:
        raise Conflict("You can't deactivate your own account.")
    with conn:
        user_repo.update(conn, user_id, {"full_name": data.full_name, "role": data.role,
                                         "is_active": 1 if data.is_active else 0})
    return get_user(conn, user_id)


def set_password(conn: sqlite3.Connection, user_id: int, new_password: str, actor: CurrentUser | None = None) -> None:
    get_user(conn, user_id)
    if len(new_password or "") < 8:
        raise ValidationFailed("Password must be at least 8 characters.",
                               {"new_password": "Password must be at least 8 characters."})
    with conn:
        user_repo.update(conn, user_id, {"password_hash": hash_password(new_password)})


def change_own_password(conn: sqlite3.Connection, actor: CurrentUser, current_password: str, new_password: str) -> None:
    row = user_repo.get(conn, actor.id)
    if not verify_password(current_password, row["password_hash"]):
        raise ValidationFailed("Current password is incorrect.", {"current_password": "Current password is incorrect."})
    set_password(conn, actor.id, new_password, actor)
