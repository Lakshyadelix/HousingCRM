"""HousingCRM web application entry point.

Run it with:   .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --reload

Request lifecycle (the same in every web CRM):
    browser --HTTP--> uvicorn --> FastAPI router --> route function (app/routes/...)
        --> service (business rules, app/services/...)
        --> repository (SQL, app/repositories/...) --> SQLite
        <-- dicts back up the chain --> JSON (API) or HTML (Jinja2 template)
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.config import Settings, load_settings
from app.db import connect, current_schema_version, migrate
from fastapi import Depends
from fastapi.responses import PlainTextResponse

from app.deps import DB, current_user_optional, require, require_user
from app.errors import AppError, NotAuthenticated, StaffOnly
from app.routes.api import leases as api_leases
from app.routes.api import maintenance as api_maintenance
from app.routes.api import properties as api_properties
from app.routes.api import reports as api_reports
from app.routes.api import tenants as api_tenants
from app.routes.web import audit as web_audit
from app.routes.web import auth as web_auth
from app.routes.web import dashboard as web_dashboard
from app.routes.web import data as web_data
from app.routes.web import documents as web_documents
from app.routes.web import leases as web_leases
from app.routes.web import maintenance as web_maintenance
from app.routes.web import outbox as web_outbox
from app.routes.web import portal as web_portal
from app.routes.web import properties as web_properties
from app.routes.web import tenants as web_tenants
from app.services import audit as audit_service
from app.web import render

# Routers that require a logged-in user for EVERY route they contain.
PROTECTED_ROUTERS = (api_tenants, api_properties, api_leases, api_maintenance, api_reports,
                     web_dashboard, web_tenants, web_properties, web_leases, web_maintenance, web_data, web_outbox, web_documents,
                     web_audit)
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Content-Security-Policy: the browser refuses to run any script that isn't from our own
# /static folder or the one CDN we use. If an attacker ever got HTML into a page (XSS),
# their inline <script> simply wouldn't execute. (That's why the templates contain no inline
# JavaScript: confirm dialogs and charts live in /static/*.js.)
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://cdn.jsdelivr.net",
    "style-src 'self' 'unsafe-inline'",   # inline style="" attributes and HTMX's indicator styles
    "img-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",            # nobody may put the CRM inside an <iframe> (clickjacking)
])
# FastAPI's interactive docs page uses inline scripts from its own template, so it gets no CSP.
CSP_EXEMPT = ("/docs", "/redoc", "/openapi.json")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("housingcrm")

STATIC_DIR = Path(__file__).parent / "static"


def _is_api(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def create_app(settings: Settings | None = None) -> FastAPI:
    """App factory: tests call this with their own Settings (e.g. a temp database)."""
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Startup: bring the database schema up to date before serving any request.
        if settings.demo_mode:
            from app.demo import rebuild_demo_database

            rebuild_demo_database(settings)
        conn = connect(settings.db_path)
        try:
            ran = migrate(conn)
            log.info("Database %s ready (schema %s, %d new migration(s))",
                     settings.db_path, current_schema_version(conn), len(ran))
        finally:
            conn.close()
        yield

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="A from-scratch tenancy & property management CRM.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # ---------------------------------------------------------------- routers
    app.include_router(web_auth.router)  # login page must be reachable without a session
    app.include_router(web_portal.public_router)  # invitation links: the tenant has no password yet
    app.include_router(web_portal.router, dependencies=[Depends(require("portal"))])  # tenants only
    for module in PROTECTED_ROUTERS:
        app.include_router(module.router, dependencies=[Depends(require_user)])

    # ------------------------------------------------------- error handling
    def _attach_user(request: Request) -> None:
        """Error pages still show the nav for logged-in users, even if no route dependency ran."""
        if not hasattr(request.state, "user"):
            conn = connect(settings.db_path)
            try:
                current_user_optional(request, conn)
            finally:
                conn.close()

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        if _is_api(request):
            return JSONResponse({"detail": exc.message, "errors": exc.field_errors}, status_code=exc.status_code)
        if isinstance(exc, NotAuthenticated):
            return RedirectResponse(f"/login?next={quote(str(request.url.path))}", status_code=303)
        if isinstance(exc, StaffOnly) and request.method == "GET":
            return RedirectResponse("/portal", status_code=303)   # a tenant wandered onto a staff page
        _attach_user(request)
        return render(request, "error.html", exc.status_code, code=exc.status_code, message=exc.message)

    @app.exception_handler(RequestValidationError)
    async def body_invalid(request: Request, exc: RequestValidationError):
        """Bad JSON bodies get the same {detail, errors: {field: message}} shape as service errors."""
        errors: dict[str, str] = {}
        for err in exc.errors():
            loc = [str(part) for part in err["loc"] if part not in ("body", "query", "path")]
            errors.setdefault(loc[0] if loc else "__all__", err["msg"])
        return JSONResponse({"detail": "Please fix the highlighted fields.", "errors": errors}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        """A bug: log the full traceback with a short reference, show the user a calm page with that reference."""
        ref = uuid.uuid4().hex[:8]
        log.exception("Unhandled error ref=%s on %s %s", ref, request.method, request.url.path)
        if _is_api(request):
            return JSONResponse({"detail": "Internal error", "reference": ref}, status_code=500)
        try:
            _attach_user(request)
        except Exception:  # noqa: BLE001 - the error page must never fail itself
            request.state.user = None
        return render(request, "error.html", 500, code=500,
                      message=f"Something went wrong on our side. It has been logged (reference {ref}).")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if _is_api(request) or request.url.path in ("/docs", "/openapi.json"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        message = "Page not found." if exc.status_code == 404 else str(exc.detail)
        _attach_user(request)
        return render(request, "error.html", exc.status_code, code=exc.status_code, message=message)

    # ------------------------------------------------------------ middleware
    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        """One log line per request: method, path, status, time taken. (Static files are skipped.)"""
        start = time.perf_counter()
        response = await call_next(request)
        if not request.url.path.startswith("/static"):
            user = getattr(getattr(request.state, "user", None), "email", "-")
            path = request.url.path
            if path.startswith("/portal/setup/"):
                path = "/portal/setup/[token]"   # never write one-time secrets into log files
            log.info("%s %s -> %s in %.0fms user=%s", request.method, path, response.status_code,
                     (time.perf_counter() - start) * 1000, user)
        return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        """Headers that tell the browser to switch on its built-in protections."""
        response = await call_next(request)
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")   # don't guess file types
        headers.setdefault("Referrer-Policy", "same-origin")      # don't leak URLs to other sites
        headers.setdefault("X-Frame-Options", "DENY")             # older browsers' clickjacking guard
        headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if not request.url.path.startswith(CSP_EXEMPT):
            headers.setdefault("Content-Security-Policy", CSP)
        if settings.is_production:
            # HSTS: once seen, the browser only ever uses HTTPS for this site.
            headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.middleware("http")
    async def remember_client_ip(request: Request, call_next):
        """Make the caller's IP available to the audit log without passing it everywhere."""
        token = audit_service.current_ip.set(request.client.host if request.client else None)
        try:
            return await call_next(request)
        finally:
            audit_service.current_ip.reset(token)

    @app.middleware("http")
    async def check_origin(request: Request, call_next):
        """CSRF defence #2: browsers send an Origin (or Referer) header with form posts.
        If it names a different site, someone else's page is trying to submit a form
        to us using the user's cookie — refuse it. (Defence #1 is SameSite=Lax cookies.)"""
        if request.method in UNSAFE_METHODS:
            source = request.headers.get("origin") or request.headers.get("referer")
            if source and source != "null":
                from urllib.parse import urlparse

                if urlparse(source).netloc != request.headers.get("host"):
                    return PlainTextResponse("Cross-site request blocked.", status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def clear_flash(request: Request, call_next):
        """A flash message is shown once: drop its cookie after the page that displays it."""
        response = await call_next(request)
        if "flash" in request.cookies and not 300 <= response.status_code < 400:
            response.delete_cookie("flash")
        return response

    # ---------------------------------------------------------- system routes
    @app.get("/health", tags=["system"])
    def health(conn: DB) -> dict:
        """Liveness + database check. Used by humans, tests and uptime monitors."""
        conn.execute("SELECT 1").fetchone()
        return {
            "status": "ok",
            "app": settings.app_name,
            "version": __version__,
            "schema_version": current_schema_version(conn),
        }

    @app.get("/", include_in_schema=False)
    def home(request: Request, conn: DB):
        user = current_user_optional(request, conn)
        return RedirectResponse("/portal" if user and user.is_tenant else "/dashboard", status_code=303)

    return app


# The object uvicorn imports: `uvicorn app.main:app`
app = create_app()
