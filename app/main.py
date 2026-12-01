"""HousingCRM web application entry point.

Run it with:   .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --reload

Request lifecycle (the same in every web CRM):
    browser --HTTP--> uvicorn --> FastAPI router --> route function
        --> (dependency) get_db() opens a DB connection
        --> SQL runs --> result turned into JSON/HTML --> HTTP response
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import HTMLResponse

from app import __version__
from app.config import Settings, load_settings
from app.db import connect, current_schema_version, migrate
from app.deps import get_db

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("housingcrm")

DB = Annotated[sqlite3.Connection, Depends(get_db)]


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
        # Shutdown: nothing to clean up yet.

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="A from-scratch tenancy & property management CRM.",
        lifespan=lifespan,
    )
    app.state.settings = settings

    @app.get("/health", tags=["system"])
    def health(conn: DB) -> dict:
        """Liveness + database check. Used by humans, tests and (later) uptime monitors."""
        conn.execute("SELECT 1").fetchone()
        return {
            "status": "ok",
            "app": settings.app_name,
            "version": __version__,
            "schema_version": current_schema_version(conn),
        }

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home() -> str:
        # Placeholder landing page; the real UI arrives in Milestone 2.
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{settings.app_name}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem;line-height:1.5}}</style>
</head><body>
<h1>{settings.app_name} <small>v{__version__}</small></h1>
<p>The server is running. The user interface arrives in Milestone 2.</p>
<ul>
  <li><a href="/docs">Interactive API docs (Swagger UI)</a></li>
  <li><a href="/health">Health check (JSON)</a></li>
</ul>
</body></html>"""

    return app


# The object uvicorn imports: `uvicorn app.main:app`
app = create_app()
