"""FastAPI dependencies — small functions FastAPI calls for us before a route runs.

Routes declare what they need in their signature, e.g.

    def edit_tenant(conn: DB, user: Editor): ...

and FastAPI runs get_db() and require("edit") first. If the user isn't logged in
or lacks the permission, the route never runs at all.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request, Response

from app.db import connect
from app.errors import NotAuthenticated, PermissionDenied, StaffOnly
from app.repositories import users as user_repo
from app.security import CurrentUser, can, password_fingerprint, sign, unsign

SESSION_COOKIE = "housingcrm_session"


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """One database connection per HTTP request, always closed afterwards."""
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


# Shorthand used in route signatures:  def route(conn: DB): ...
DB = Annotated[sqlite3.Connection, Depends(get_db)]


# ------------------------------------------------------------------ sessions
def start_session(response: Response, request: Request, user_row: dict) -> None:
    settings = request.app.state.settings
    payload = {
        "uid": user_row["id"],
        "fp": password_fingerprint(user_row["password_hash"]),
        "exp": int(time.time()) + settings.session_hours * 3600,
    }
    response.set_cookie(
        SESSION_COOKIE,
        sign(payload, settings.secret_key),
        max_age=settings.session_hours * 3600,
        httponly=True,        # JavaScript can't read it -> XSS can't steal it
        samesite="lax",       # not sent on cross-site POSTs -> first line of CSRF defence
        secure=settings.cookie_secure,
    )


def end_session(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE)


def current_user_optional(request: Request, conn: DB) -> CurrentUser | None:
    """Who is making this request? None if not logged in (or the session is invalid)."""
    user = None
    token = request.cookies.get(SESSION_COOKIE)
    payload = unsign(token, request.app.state.settings.secret_key) if token else None
    if payload:
        row = user_repo.get(conn, payload.get("uid", 0))
        # Re-check the database on every request: deactivated users and changed
        # passwords take effect immediately, not when the cookie expires.
        if row and row["is_active"] and payload.get("fp") == password_fingerprint(row["password_hash"]):
            user = CurrentUser(id=row["id"], email=row["email"], full_name=row["full_name"], role=row["role"],
                               tenant_id=row["tenant_id"])
    request.state.user = user
    return user


def require_login(user: Annotated[CurrentUser | None, Depends(current_user_optional)]) -> CurrentUser:
    """Anyone logged in: staff OR tenant."""
    if user is None:
        raise NotAuthenticated("Please log in.")
    return user


def require_user(user: Annotated[CurrentUser, Depends(require_login)]) -> CurrentUser:
    """A logged-in STAFF member. Every staff router depends on this (see PROTECTED_ROUTERS in
    main.py), so the staff/tenant wall is one check in one place, not something each route
    must remember."""
    if not can(user.role, "view"):
        raise StaffOnly("This part of HousingCRM is for staff. Your tenant portal is at /portal.")
    return user


def require(permission: str):
    """Dependency factory: require("edit") -> a dependency that checks that permission."""

    def checker(user: Annotated[CurrentUser, Depends(require_login)]) -> CurrentUser:
        if not can(user.role, permission):
            if user.is_tenant:
                raise StaffOnly("This part of HousingCRM is for staff. Your tenant portal is at /portal.")
            raise PermissionDenied(f"Your role ({user.role}) doesn't allow this action.")
        return user

    return checker


User = Annotated[CurrentUser, Depends(require_user)]          # any logged-in STAFF user
Editor = Annotated[CurrentUser, Depends(require("edit"))]     # manager or admin
Admin = Annotated[CurrentUser, Depends(require("admin"))]     # admin only
PortalUser = Annotated[CurrentUser, Depends(require("portal"))]  # a tenant, in their portal
