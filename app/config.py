"""Application settings.

Settings come from environment variables so the same code can run against a
dev database, a test database, or a production one without edits.

    HOUSINGCRM_DB_PATH        path to the SQLite file (default: data/housingcrm.db)
    HOUSINGCRM_CURRENCY       ISO currency code shown in the UI (default: GBP)
    HOUSINGCRM_SECRET_KEY     key that signs session cookies (default: generated once
                              and saved in data/.secret_key)
    HOUSINGCRM_COOKIE_SECURE  "1" to send cookies over HTTPS only (set this in production)
    HOUSINGCRM_SESSION_HOURS  how long a login lasts (default: 12)

  Hosting (see docs/DEPLOYMENT.md):
    HOUSINGCRM_ENV            "production" turns on the strict checks below (default: development)
                              - refuses to start without a HOUSINGCRM_SECRET_KEY of 32+ characters
                              - secure (HTTPS-only) cookies and an HSTS header
    HOUSINGCRM_DEMO_MODE      "1" = public demo: the database is wiped and re-seeded on every start,
                              the shared demo logins are shown on the login page, and those
                              shared accounts can't be locked out or have their password changed
    HOUSINGCRM_BASE_URL       public address used in links inside emails (default: Render's
                              RENDER_EXTERNAL_URL if present, else http://localhost:8000)

  Email (M10):
    HOUSINGCRM_EMAIL_BACKEND  "outbox" (default): emails are kept in the database and shown on the
                              Outbox page, nothing leaves the server. "smtp": really send them.
                              Demo mode always uses "outbox".
    HOUSINGCRM_EMAIL_FROM     sender address (default: HousingCRM <no-reply@example.com>)
    HOUSINGCRM_SMTP_HOST / _PORT (587) / _USER / _PASSWORD   mail server for the smtp backend (STARTTLS)

  Documents (M11):
    HOUSINGCRM_MAX_UPLOAD_MB  largest file accepted (default: 10). Files go in <db folder>/uploads

    HOUSINGCRM_ADMIN_PASSWORD password for the seeded admin account. In production it's never
                              the published demo one; if unset, admin gets a random password nobody knows
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    db_path: Path
    secret_key: str = "insecure-test-key-change-me"
    currency: str = "GBP"
    app_name: str = "HousingCRM"
    cookie_secure: bool = False
    session_hours: int = 12
    env: str = "development"
    demo_mode: bool = False
    admin_password: str | None = None
    base_url: str = "http://localhost:8000"
    email_backend: str = "outbox"
    email_from: str = "HousingCRM <no-reply@example.com>"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    max_upload_mb: int = 10

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def backup_dir(self) -> Path:
        return self.db_path.parent / "backups"

    @property
    def upload_dir(self) -> Path:
        return self.db_path.parent / "uploads"


def _secret_key(data_dir: Path) -> str:
    """Use the env var if set; otherwise create a random key once and reuse it."""
    if os.environ.get("HOUSINGCRM_SECRET_KEY"):
        return os.environ["HOUSINGCRM_SECRET_KEY"]
    key_file = data_dir / ".secret_key"
    if key_file.exists():
        return key_file.read_text().strip()
    data_dir.mkdir(parents=True, exist_ok=True)
    key = secrets.token_hex(32)
    key_file.write_text(key)
    return key


class ConfigError(RuntimeError):
    """The environment is unsafe to run in; the app refuses to start rather than run insecurely."""


def _flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def load_settings() -> Settings:
    db_path = Path(os.environ.get("HOUSINGCRM_DB_PATH", PROJECT_ROOT / "data" / "housingcrm.db"))
    env = os.environ.get("HOUSINGCRM_ENV", "development").strip().lower()
    production = env == "production"
    if production and len(os.environ.get("HOUSINGCRM_SECRET_KEY", "")) < 32:
        # A guessable key would let anyone forge a session cookie for any user, so fail loudly.
        raise ConfigError("HOUSINGCRM_SECRET_KEY must be set to a random value of 32+ characters in production.")
    return Settings(
        db_path=db_path,
        secret_key=_secret_key(db_path.parent),
        currency=os.environ.get("HOUSINGCRM_CURRENCY", "GBP"),
        cookie_secure=_flag("HOUSINGCRM_COOKIE_SECURE", "1" if production else "0"),
        session_hours=int(os.environ.get("HOUSINGCRM_SESSION_HOURS", "12")),
        env=env,
        demo_mode=_flag("HOUSINGCRM_DEMO_MODE"),
        admin_password=os.environ.get("HOUSINGCRM_ADMIN_PASSWORD") or None,
        base_url=(os.environ.get("HOUSINGCRM_BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL")
                  or "http://localhost:8000").rstrip("/"),
        email_backend=os.environ.get("HOUSINGCRM_EMAIL_BACKEND", "outbox").strip().lower(),
        email_from=os.environ.get("HOUSINGCRM_EMAIL_FROM", "HousingCRM <no-reply@example.com>"),
        smtp_host=os.environ.get("HOUSINGCRM_SMTP_HOST") or None,
        smtp_port=int(os.environ.get("HOUSINGCRM_SMTP_PORT", "587")),
        smtp_user=os.environ.get("HOUSINGCRM_SMTP_USER") or None,
        smtp_password=os.environ.get("HOUSINGCRM_SMTP_PASSWORD") or None,
        max_upload_mb=int(os.environ.get("HOUSINGCRM_MAX_UPLOAD_MB", "10")),
    )
