"""Application settings.

Settings come from environment variables so the same code can run against a
dev database, a test database, or a production one without edits.

    HOUSINGCRM_DB_PATH        path to the SQLite file (default: data/housingcrm.db)
    HOUSINGCRM_CURRENCY       ISO currency code shown in the UI (default: GBP)
    HOUSINGCRM_SECRET_KEY     key that signs session cookies (default: generated once
                              and saved in data/.secret_key)
    HOUSINGCRM_COOKIE_SECURE  "1" to send cookies over HTTPS only (set this in production)
    HOUSINGCRM_SESSION_HOURS  how long a login lasts (default: 12)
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

    @property
    def backup_dir(self) -> Path:
        return self.db_path.parent / "backups"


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


def load_settings() -> Settings:
    db_path = Path(os.environ.get("HOUSINGCRM_DB_PATH", PROJECT_ROOT / "data" / "housingcrm.db"))
    return Settings(
        db_path=db_path,
        secret_key=_secret_key(db_path.parent),
        currency=os.environ.get("HOUSINGCRM_CURRENCY", "GBP"),
        cookie_secure=os.environ.get("HOUSINGCRM_COOKIE_SECURE", "0") == "1",
        session_hours=int(os.environ.get("HOUSINGCRM_SESSION_HOURS", "12")),
    )
