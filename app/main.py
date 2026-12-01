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
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.config import Settings, load_settings
from app.db import connect, current_schema_version, migrate
from app.deps import DB
from app.errors import AppError, NotAuthenticated
from app.routes.api import properties as api_properties
from app.routes.api import tenants as api_tenants
from app.routes.web import properties as web_properties
from app.routes.web import tenants as web_tenants
from app.web import render

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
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
    for module in (api_tenants, api_properties, web_tenants, web_properties):
        app.include_router(module.router)

    # ------------------------------------------------------- error handling
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        if _is_api(request):
            return JSONResponse({"detail": exc.message, "errors": exc.field_errors}, status_code=exc.status_code)
        if isinstance(exc, NotAuthenticated):
            return RedirectResponse(f"/login?next={quote(str(request.url.path))}", status_code=303)
        return render(request, "error.html", exc.status_code, code=exc.status_code, message=exc.message)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if _is_api(request) or request.url.path in ("/docs", "/openapi.json"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        message = "Page not found." if exc.status_code == 404 else str(exc.detail)
        return render(request, "error.html", exc.status_code, code=exc.status_code, message=message)

    # ------------------------------------------------------------ middleware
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
    def home():
        return RedirectResponse("/tenants", status_code=303)

    return app


# The object uvicorn imports: `uvicorn app.main:app`
app = create_app()
