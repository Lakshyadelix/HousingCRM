"""Tenant portal: invitations (staff side) and the actions a tenant can take (portal side).

Invitation flow
    staff clicks "Invite to portal" on a tenant
      -> a users row (role 'tenant', random unusable password) + a one-time token
      -> email with  {base_url}/portal/setup/<token>  queued in the outbox and delivered
    tenant opens the link, picks a password -> token marked used -> logged in -> /portal

The token is 32 random bytes (secrets.token_urlsafe). Only its SHA-256 is stored, it expires
after INVITE_DAYS, it works once, and sending a new invite deletes any older unused ones.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.errors import Conflict, NotFound, ValidationFailed
from app.repositories import base
from app.repositories import maintenance as maintenance_repo
from app.repositories import outbox as outbox_repo
from app.repositories import portal as repo
from app.repositories import tenants as tenant_repo
from app.repositories import users as user_repo
from app.schemas import MaintenanceIn, parse
from app.security import MIN_PASSWORD_LENGTH, hash_password
from app.services import audit, notifications
from app.services import maintenance as maintenance_svc
from app.services.users import to_current_user

INVITE_DAYS = 7


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(moment: datetime) -> str:
    """Same text format SQLite's strftime('%Y-%m-%dT%H:%M:%fZ') produces, so strings compare correctly."""
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def is_shared_demo_login(settings: Settings, email: str | None) -> bool:
    from app.seed import PUBLIC_DEMO_EMAILS

    return bool(settings.demo_mode and email and email.lower() in PUBLIC_DEMO_EMAILS)


# ================================================================== staff side
def account_for_tenant(conn: sqlite3.Connection, tenant_id: int) -> dict | None:
    """The tenant's portal login with a computed state: invited / active / disabled."""
    account = user_repo.get_for_tenant(conn, tenant_id)
    if not account:
        return None
    invite = repo.latest_invite(conn, account["id"])
    if not account["is_active"]:
        state = "disabled"
    elif invite and invite["used_at"] is None:
        state = "invited" if invite["expires_at"] > _stamp(_now()) else "invite_expired"
    else:
        state = "active"   # accepted an invite (or was created with a password, like the demo login)
    return {**account, "state": state, "invite": invite}


def invite_tenant(conn: sqlite3.Connection, settings: Settings, tenant_id: int, actor=None) -> str:
    """Create (or re-invite) the tenant's portal login and email them a set-password link.
    Returns the address the invitation went to."""
    tenant = tenant_repo.get(conn, tenant_id)
    if not tenant:
        raise NotFound(f"Tenant {tenant_id} not found.")
    email = (tenant["email"] or "").strip()
    if not email:
        raise ValidationFailed("Add an email address to this tenant first: the invitation is sent by email.")
    if is_shared_demo_login(settings, email):
        raise Conflict("This is the shared demo tenant login, so it can't be re-invited.")
    account = user_repo.get_for_tenant(conn, tenant_id)
    clash = user_repo.get_by_email(conn, email)
    if clash and (not account or clash["id"] != account["id"]):
        raise Conflict(f"{email} already belongs to another login (staff or another tenant). "
                       "Each login needs its own email address.")

    token = secrets.token_urlsafe(32)
    full_name = f"{tenant['first_name']} {tenant['last_name']}"
    subject, body = notifications.render_email(
        "portal_invite.txt", tenant=tenant, link=f"{settings.base_url}/portal/setup/{token}",
        days=INVITE_DAYS, app_name=settings.app_name)
    with conn:
        if account is None:
            # A random password nobody knows: the account can't be logged into until the invite is used.
            user_id = user_repo.create(conn, {"email": email, "full_name": full_name, "role": "tenant",
                                              "tenant_id": tenant_id,
                                              "password_hash": hash_password(secrets.token_urlsafe(32))})
        else:
            user_id = account["id"]
            user_repo.update(conn, user_id, {"email": email, "full_name": full_name})  # keep in step with the record
        conn.execute("DELETE FROM portal_invites WHERE user_id = ? AND used_at IS NULL", (user_id,))
        base.insert(conn, "portal_invites", {
            "user_id": user_id, "token_hash": hash_token(token),
            "expires_at": _stamp(_now() + timedelta(days=INVITE_DAYS)),
            "created_by": actor.id if actor else None})
        outbox_repo.enqueue(conn, {
            # Keyed on the token, not the invite id: SQLite reuses the id of a deleted row, and a
            # re-invite deletes the old one, so an id-based key would silently drop the new email.
            "kind": "portal_invite", "dedupe_key": f"invite:{hash_token(token)[:24]}", "to_address": email,
            "subject": subject, "body": body, "entity_type": "tenant", "entity_id": tenant_id})
        audit.record(conn, actor, "portal_invite", "tenant", tenant_id, {"portal_email": [None, email]})
    notifications.deliver(conn, settings)
    return email


def set_access(conn: sqlite3.Connection, settings: Settings, tenant_id: int, active: bool, actor=None) -> None:
    account = user_repo.get_for_tenant(conn, tenant_id)
    if not account:
        raise NotFound("This tenant has no portal login yet.")
    if is_shared_demo_login(settings, account["email"]):
        raise Conflict("This is the shared demo tenant login, so it can't be switched off.")
    with conn:
        user_repo.update(conn, account["id"], {"is_active": 1 if active else 0})
        if not active:
            conn.execute("DELETE FROM portal_invites WHERE user_id = ? AND used_at IS NULL", (account["id"],))
        audit.record(conn, actor, "portal_enable" if active else "portal_disable", "tenant", tenant_id)


# ================================================================== invite acceptance
def find_invite(conn: sqlite3.Connection, token: str) -> dict | None:
    """A usable invite for this token, or None (unknown, used, expired, or access disabled)."""
    invite = repo.invite_by_hash(conn, hash_token(token or ""))
    if not invite or invite["used_at"] or not invite["is_active"] or invite["expires_at"] <= _stamp(_now()):
        return None
    return invite


def accept_invite(conn: sqlite3.Connection, token: str, password: str, confirm: str) -> dict:
    """Set the tenant's password from an invite link. Returns the users row (for start_session)."""
    invite = find_invite(conn, token)
    if not invite:
        raise NotFound("This link is invalid, has already been used, or has expired.")
    errors = {}
    if len(password or "") < MIN_PASSWORD_LENGTH:
        errors["password"] = f"Use at least {MIN_PASSWORD_LENGTH} characters."
    elif len(password) > 200:
        errors["password"] = "That's too long (200 characters at most)."
    elif password != confirm:
        errors["confirm_password"] = "The two passwords don't match."
    if errors:
        raise ValidationFailed("Please fix the highlighted fields.", errors)
    with conn:
        # "AND used_at IS NULL" makes this the single-use guarantee: if two requests race with
        # the same link, only one UPDATE changes a row; the other sees rowcount 0 and fails.
        used = conn.execute("UPDATE portal_invites SET used_at = ? WHERE id = ? AND used_at IS NULL",
                            (_stamp(_now()), invite["id"])).rowcount
        if used != 1:
            raise NotFound("This link has already been used.")
        user_repo.update(conn, invite["user_id"], {"password_hash": hash_password(password)})
        row = user_repo.get(conn, invite["user_id"])
        audit.record(conn, to_current_user(row), "portal_setup", "tenant", invite["tenant_id"],
                     {"portal_email": [None, invite["email"]]})
    return row


# ================================================================== portal side (scoped reads)
def my_lease(conn: sqlite3.Connection, tenant_id: int, lease_id: int) -> dict:
    lease = repo.lease(conn, tenant_id, lease_id)
    if not lease:
        raise NotFound("Lease not found.")
    return lease


def my_repair(conn: sqlite3.Connection, tenant_id: int, request_id: int) -> dict:
    item = repo.repair(conn, tenant_id, request_id)
    if not item:
        raise NotFound("Repair request not found.")
    return item


def can_see_document(conn: sqlite3.Connection, tenant_id: int, doc: dict) -> bool:
    kind, entity_id = doc["entity_type"], doc["entity_id"]
    if kind == "tenant":
        return entity_id == tenant_id
    if kind == "lease":
        return repo.lease(conn, tenant_id, entity_id) is not None
    if kind == "maintenance":
        return repo.repair(conn, tenant_id, entity_id) is not None
    return False


# ================================================================== portal side (actions)
URGENT_HELP = "No heating or hot water, a leak you can't stop, no power, or anything unsafe."


def report_repair(conn: sqlite3.Connection, tenant_id: int, form: dict, actor) -> dict:
    """A tenant logs a repair. The unit must be one of THEIR active homes: the form's
    <select> only offers those, but a hand-crafted POST could send any unit id."""
    unit_ids = {u["id"] for u in repo.active_units(conn, tenant_id)}
    try:
        unit_id = int(form.get("unit_id") or 0)
    except ValueError:
        unit_id = 0
    if unit_id not in unit_ids:
        raise ValidationFailed("Please fix the highlighted fields.", {"unit_id": "Choose one of your homes."})
    data = parse(MaintenanceIn, {
        "unit_id": unit_id, "reported_by_tenant_id": tenant_id,
        "title": form.get("title", ""), "description": form.get("description") or None,
        "category": form.get("category") or "general",
        # Tenants don't pick a priority (everything would be "emergency"); they answer one question.
        "priority": "emergency" if form.get("urgent") else "medium"})
    return maintenance_svc.create_request(conn, data, actor=actor)


def add_comment(conn: sqlite3.Connection, tenant_id: int, request_id: int, body: str, actor) -> None:
    item = my_repair(conn, tenant_id, request_id)
    body = (body or "").strip()
    if not body:
        raise ValidationFailed("Write something before sending.", {"body": "Required."})
    if len(body) > 2000:
        raise ValidationFailed("Please keep it under 2,000 characters.", {"body": "Too long."})
    if item["status"] in ("closed", "cancelled"):
        raise Conflict("This request is closed. Please report a new repair instead.")
    with conn:
        maintenance_repo.add_note(conn, request_id, actor.id, body, visible_to_tenant=True)
        audit.record(conn, actor, "tenant_comment", "maintenance", request_id, {"note": [None, body]})
