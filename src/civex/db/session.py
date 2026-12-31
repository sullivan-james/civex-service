from __future__ import annotations

from functools import cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from civex.config import load_config
from civex.db.engine import enable_sqlite_foreign_keys


@cache
def _engine() -> Engine:
    """One engine per process — cached after first call."""
    config = load_config()
    return enable_sqlite_foreign_keys(create_engine(config.db.url))
