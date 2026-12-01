"""Domain errors.

Services raise these; ``app/main.py`` turns them into the right HTTP response
(JSON for /api/..., an HTML page or re-rendered form for the web UI).
Keeping HTTP details out of the services means the same rules work from the
web UI, the JSON API, the CLI and tests.
"""

from __future__ import annotations


class AppError(Exception):
    status_code = 400

    def __init__(self, message: str, field_errors: dict[str, str] | None = None):
        super().__init__(message)
        self.message = message
        self.field_errors = field_errors or {}


class NotFound(AppError):
    status_code = 404


class ValidationFailed(AppError):
    status_code = 422


class Conflict(AppError):
    """The request is valid but clashes with current state (e.g. deleting a property that has units)."""
    status_code = 409


class NotAuthenticated(AppError):
    status_code = 401


class PermissionDenied(AppError):
    status_code = 403


class StaffOnly(PermissionDenied):
    """A tenant (portal login) asked for a staff page. Web pages redirect them to /portal."""
