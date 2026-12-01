"""Authentication building blocks, written out so you can see how they work.

1. PASSWORD HASHING — we never store passwords. We store
   scrypt(password, random_salt). scrypt is deliberately slow and memory-hungry,
   so an attacker who steals the database can't cheaply guess passwords.
   Stored format:  scrypt$<n>$<r>$<p>$<salt hex>$<hash hex>

2. SESSION COOKIES — after login the browser keeps a cookie like
   "<base64 payload>.<base64 signature>". The signature is an HMAC of the payload
   made with the server's secret key, so the user can READ the payload but can't
   CHANGE it (e.g. swap their user id for an admin's) without the signature failing.

3. ROLES & PERMISSIONS (RBAC) — each user has one role; each role grants a set of
   permissions; every route declares the permission it needs.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

# ----------------------------------------------------------------- passwords
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1
MIN_PASSWORD_LENGTH = 8


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, n, r, p, salt_hex, digest_hex = stored.split("$")
        if algorithm != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p),
                                dklen=len(digest_hex) // 2)
    except (ValueError, TypeError):
        return False
    # compare_digest takes the same time whether the first or last byte differs,
    # so response timing can't leak how close a guess was.
    return hmac.compare_digest(digest.hex(), digest_hex)


def password_fingerprint(password_hash: str) -> str:
    """Short value stored in the session; changes when the password changes, logging out old sessions."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:12]


# ------------------------------------------------------------ signed tokens
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(payload: dict, secret: str) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = _b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{signature}"


def unsign(token: str, secret: str) -> dict | None:
    """Return the payload if the signature is valid and it hasn't expired, else None."""
    try:
        body, signature = token.split(".", 1)
        expected = _b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            return None
        payload = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if payload.get("exp", 0) < time.time():
        return None
    return payload


# --------------------------------------------------------- roles & permissions
ROLES = ("admin", "manager", "viewer", "tenant")

# "view" is the STAFF permission: every back-office page needs it. A tenant (M12) has only
# "portal", so a tenant login can't open a single staff page, even by typing its URL.
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {"view"},
    "manager": {"view", "edit"},
    "admin": {"view", "edit", "admin"},
    "tenant": {"portal"},
}


def can(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())


@dataclass(frozen=True)
class CurrentUser:
    """The logged-in user, attached to each request."""

    id: int
    email: str
    full_name: str
    role: str
    tenant_id: int | None = None   # set only for tenant (portal) logins

    @property
    def is_tenant(self) -> bool:
        return self.role == "tenant"

    @property
    def can_edit(self) -> bool:
        return can(self.role, "edit")

    @property
    def is_admin(self) -> bool:
        return can(self.role, "admin")
