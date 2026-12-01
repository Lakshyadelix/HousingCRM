"""Application settings.

Settings come from environment variables so the same code can run against a
dev database, a test database, or a production one without edits.

    HOUSINGCRM_DB_PATH    path to the SQLite file (default: data/housingcrm.db)
    HOUSINGCRM_CURRENCY   ISO currency code shown in the UI (default: GBP)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    db_path: Path
    currency: str = "GBP"
    app_name: str = "HousingCRM"


def load_settings() -> Settings:
    db_path = Path(os.environ.get("HOUSINGCRM_DB_PATH", PROJECT_ROOT / "data" / "housingcrm.db"))
    currency = os.environ.get("HOUSINGCRM_CURRENCY", "GBP")
    return Settings(db_path=db_path, currency=currency)
