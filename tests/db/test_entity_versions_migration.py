"""Migration f4b1d8e2a6c7: `entity_versions` and `entity_departures`."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from sqlalchemy import Engine, create_engine, inspect

from .test_partitioning import _alembic, needs_pg, pg_schema  # noqa: F401 (fixture)

TABLES = {"entity_versions", "entity_departures"}
COLUMNS = {"versions_to", "versions_from"}


def _up_down_up(engine: Engine) -> None:
    def there() -> tuple[set[str], set[str]]:
        seen = inspect(engine)
        columns = {c["name"] for c in seen.get_columns("sync_meta")}
        return TABLES & set(seen.get_table_names()), COLUMNS & columns

    with engine.connect() as c:
        config = _alembic()
        config.attributes["connection"] = c
        for to, wanted in (
            ("f4b1d8e2a6c7", (TABLES, COLUMNS)),
            ("c3f8a1d6e9b4", (set(), set())),
            ("f4b1d8e2a6c7", (TABLES, COLUMNS)),
        ):
            (command.downgrade if to[0] == "c" else command.upgrade)(config, to)
            c.commit()
            assert there() == wanted


def test_sqlite_up_down_up(tmp_path: Path) -> None:
    _up_down_up(create_engine(f"sqlite:///{tmp_path / 'p.db'}"))


@needs_pg
def test_postgres_up_down_up(pg_schema: Engine) -> None:  # noqa: F811
    _up_down_up(pg_schema)
