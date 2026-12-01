"""Login, logout, own account, and user management (admin) pages."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB, Admin, User, current_user_optional, end_session, start_session
from app.errors import Conflict, NotFound, ValidationFailed
from app.repositories import users as user_repo
from app.schemas import PasswordChange, UserCreate, UserUpdate, parse
from app.seed import PUBLIC_DEMO_EMAILS, demo_logins
from app.services import users as svc
from app.web import form_dict, redirect, render

router = APIRouter(include_in_schema=False)

ROLE_OPTIONS = [("viewer", "Viewer — read only"), ("manager", "Manager — can edit records"),
                ("admin", "Admin — everything, incl. users & audit")]


def _shared_demo_account(request: Request, email: str) -> bool:
    return request.app.state.settings.demo_mode and email.lower() in PUBLIC_DEMO_EMAILS


def _login_context(request: Request) -> dict:
    return {"demo_logins": demo_logins() if request.app.state.settings.demo_mode else []}


def _landing(user, next_url: str | None) -> str:
    """Where to go after login. Tenants always end up inside /portal."""
    target = _safe_next(next_url)
    if user.role == "tenant" and not target.startswith("/portal"):
        return "/portal"
    return target


def _safe_next(url: str | None) -> str:
    """Only allow redirects to our own pages (prevents 'open redirect' phishing tricks)."""
    if url and url.startswith("/") and not url.startswith("//") and not url.startswith("/\\"):
        return url
    return "/"


# --------------------------------------------------------------- login/logout
@router.get("/login")
def login_page(request: Request, conn: DB, next: str = "/"):
    user = current_user_optional(request, conn)
    if user:
        return redirect(_landing(user, next))
    return render(request, "auth/login.html", next=next, **_login_context(request))


@router.post("/login")
async def login_submit(request: Request, conn: DB):
    f = await form_dict(request)
    try:
        demo = request.app.state.settings.demo_mode
        user = svc.authenticate(conn, f.get("email", ""), f.get("password", ""),
                                no_lockout=PUBLIC_DEMO_EMAILS if demo else frozenset())
    except ValidationFailed as exc:
        return render(request, "auth/login.html", 401, next=f.get("next", "/"), error=exc.message,
                      f={"email": f.get("email", "")}, **_login_context(request))
    response = redirect(_landing(user, f.get("next")), f"Welcome, {user.full_name}.")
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
    if _shared_demo_account(request, user.email):
        return render(request, "auth/account.html", 403,
                      errors={"__all__": "This is a shared demo account, so its password can't be changed."})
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
def _staff_user(conn, user_id: int) -> dict:
    target = svc.get_user(conn, user_id)
    if target["role"] == "tenant":
        raise NotFound("Tenant portal logins are managed from the tenant's page.")
    return target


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
    target = _staff_user(conn, user_id)
    return render(request, "auth/user_form.html", edit_user=target, f=target, roles=ROLE_OPTIONS)


@router.post("/users/{user_id}/edit")
async def user_update(request: Request, user_id: int, conn: DB, user: Admin):
    target = _staff_user(conn, user_id)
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
