"""Public demo mode (HOUSINGCRM_DEMO_MODE=1).

Free hosting tiers don't keep files between restarts, so instead of fighting that the
demo embraces it: every start wipes the database and loads fresh demo data. Visitors
can click anything; the next restart (or redeploy) puts everything back.
"""

from __future__ import annotations

import logging
import secrets
import shutil
from pathlib import Path

from app.config import Settings
from app.db import connect, migrate
from app.seed import seed

log = logging.getLogger("housingcrm")


def rebuild_demo_database(settings: Settings) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(f"{settings.db_path}{suffix}").unlink(missing_ok=True)
    uploads = settings.db_path.parent / "uploads"
    if uploads.exists():
        shutil.rmtree(uploads)
    # No admin password configured -> a random one nobody knows, so the admin account
    # can't be used by visitors (the published demo password is never used here).
    admin_password = settings.admin_password or secrets.token_urlsafe(24)
    conn = connect(settings.db_path)
    try:
        migrate(conn)
        seed(conn, admin_password=admin_password, upload_dir=settings.upload_dir)
        from app.services.notifications import run_reminders

        run_reminders(conn, settings)  # so visitors can see example reminder emails in the Outbox
    finally:
        conn.close()
    log.info("Demo mode: database rebuilt with fresh demo data%s",
             "" if settings.admin_password else " (HOUSINGCRM_ADMIN_PASSWORD not set: admin login disabled)")
