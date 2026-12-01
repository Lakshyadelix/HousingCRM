"""Login, logout, own account, and user management (admin) pages."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB, Admin, User, current_user_optional, end_session, start_session
from app.errors import Conflict, ValidationFailed
from app.repositories import users as user_repo
from app.schemas import PasswordChange, UserCreate, UserUpdate, parse
from app.services import users as svc
from app.web import form_dict, redirect, render

router = APIRouter(include_in_schema=False)

ROLE_OPTIONS = [("viewer", "Viewer — read only"), ("manager", "Manager — can edit records"),
                ("admin", "Admin — everything, incl. users & audit")]


def _safe_next(url: str | None) -> str:
    """Only allow redirects to our own pages (prevents 'open redirect' phishing tricks)."""
    if url and url.startswith("/") and not url.startswith("//") and not url.startswith("/\\"):
        return url
    return "/"


# --------------------------------------------------------------- login/logout
@router.get("/login")
def login_page(request: Request, conn: DB, next: str = "/"):
    if current_user_optional(request, conn):
        return redirect(_safe_next(next))
    return render(request, "auth/login.html", next=next)


@router.post("/login")
async def login_submit(request: Request, conn: DB):
    f = await form_dict(request)
    try:
        user = svc.authenticate(conn, f.get("email", ""), f.get("password", ""))
    except ValidationFailed as exc:
        return render(request, "auth/login.html", 401, next=f.get("next", "/"), error=exc.message,
                      f={"email": f.get("email", "")})
    response = redirect(_safe_next(f.get("next")), f"Welcome, {user.full_name}.")
    start_session(response, request, user_repo.get(conn, user.id))
    return response


@router.post("/logout")
def logout(request: Request, conn: DB):
    svc.record_logout(conn, current_user_optional(request, conn))
    response = redirect("/login", "You have been logged out.")
    end_session(response)
    return response


# ---------------------------------------------------------------- own account
@router.get("/account")
def account_page(request: Request, user: User):
    return render(request, "auth/account.html")


@router.post("/account/password")
async def account_password(request: Request, conn: DB, user: User):
    f = await form_dict(request)
    try:
        data = parse(PasswordChange, f)
        svc.change_own_password(conn, user, data.current_password, data.new_password)
    except ValidationFailed as exc:
        return render(request, "auth/account.html", 422, errors=exc.field_errors)
    # The password changed, so the old session fingerprint is now invalid: issue a fresh cookie.
    response = redirect("/account", "Password changed.")
    start_session(response, request, user_repo.get(conn, user.id))
    return response


# ------------------------------------------------------------ user management
@router.get("/users")
def user_list(request: Request, conn: DB, user: Admin):
    return render(request, "auth/users.html", users=svc.list_users(conn))


@router.get("/users/new")
def user_new(request: Request, user: Admin):
    return render(request, "auth/user_form.html", edit_user=None, f={"role": "viewer"}, roles=ROLE_OPTIONS)


@router.post("/users/new")
async def user_create(request: Request, conn: DB, user: Admin):
    f = await form_dict(request)
    try:
        svc.create_user(conn, parse(UserCreate, f), actor=user)
    except ValidationFailed as exc:
        return render(request, "auth/user_form.html", 422, edit_user=None, f=f, errors=exc.field_errors,
                      roles=ROLE_OPTIONS)
    return redirect("/users", "User created.")


@router.get("/users/{user_id}/edit")
def user_edit(request: Request, user_id: int, conn: DB, user: Admin):
    target = svc.get_user(conn, user_id)
    return render(request, "auth/user_form.html", edit_user=target, f=target, roles=ROLE_OPTIONS)


@router.post("/users/{user_id}/edit")
async def user_update(request: Request, user_id: int, conn: DB, user: Admin):
    target = svc.get_user(conn, user_id)
    f = await form_dict(request)
    f["is_active"] = "is_active" in f  # unticked checkboxes are simply absent from the form
    try:
        svc.update_user(conn, user_id, parse(UserUpdate, f), actor=user)
        if f.get("new_password"):
            svc.set_password(conn, user_id, f["new_password"], actor=user)
    except ValidationFailed as exc:
        return render(request, "auth/user_form.html", 422, edit_user=target, f=f, errors=exc.field_errors,
                      roles=ROLE_OPTIONS)
    except Conflict as exc:
        return render(request, "auth/user_form.html", 409, edit_user=target, f=f,
                      errors={"__all__": exc.message}, roles=ROLE_OPTIONS)
    return redirect("/users", "User updated.")
