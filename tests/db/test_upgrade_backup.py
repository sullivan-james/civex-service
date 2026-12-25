"""A SQLite project is copied before it is upgraded, and the copy is put back
when the upgrade does not finish."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from civex.db import migrate, upgrade_backup


def _old_engine(tmp_path: Path, behind: int = 3) -> Engine:
    """A SQLite database `behind` revisions before head, with a row to lose."""
    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    revisions = [
        r.revision for r in migrate._script_directory().walk_revisions("base", "head")
    ]
    cfg = migrate._alembic_config()
    with engine.connect() as connection:
        cfg.attributes["connection"] = connection
        cfg.attributes["layout"] = None
        command.upgrade(cfg, revisions[behind])
        connection.execute(text("CREATE TABLE keepsake (word TEXT)"))
        connection.execute(text("INSERT INTO keepsake VALUES ('kept')"))
        connection.commit()
    engine.dispose()
    return create_engine(f"sqlite:///{path}")


def _copies(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "backups").glob("before-upgrade-*.db"))


def _word(path: Path) -> str:
    with sqlite3.connect(path) as db:
        return db.execute("SELECT word FROM keepsake").fetchone()[0]


def test_an_upgrade_leaves_a_copy_of_the_project_as_it_was(tmp_path: Path) -> None:
    engine = _old_engine(tmp_path)
    before = migrate.schema_status(engine).current
    said: list[str] = []
    migrate.ensure_schema_current(engine, progress=lambda s, t, d: said.append(d))
    assert migrate.pending_migrations(engine) == []
    [copy] = _copies(tmp_path)
    assert _word(copy) == "kept"
    old = create_engine(f"sqlite:///{copy}")
    assert migrate.schema_status(old).current == before
    assert said[0] == migrate._COPYING
    assert not (tmp_path / "old.db.upgrading").exists()


def test_a_new_or_current_project_is_not_copied(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    migrate.ensure_schema_current(engine)
    again = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    migrate.ensure_schema_current(again)
    assert _copies(tmp_path) == []


def test_an_upgrade_killed_part_way_starts_again_from_the_copy(
    tmp_path: Path,
) -> None:
    """What a kill leaves: the marker, and a file between two shapes."""
    engine = _old_engine(tmp_path)
    with engine.connect() as connection:
        upgrade_backup.take(connection, "somewhere")
        connection.execute(text("DROP TABLE alembic_version"))
        connection.execute(text("DROP TABLE records"))
        connection.execute(text("UPDATE keepsake SET word = 'half done'"))
        connection.commit()
    engine.dispose()

    reopened = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    migrate.ensure_schema_current(reopened)
    assert migrate.pending_migrations(reopened) == []
    assert _word(tmp_path / "old.db") == "kept"
    with reopened.connect() as connection:
        connection.execute(text("SELECT count(*) FROM records"))
    assert not (tmp_path / "old.db.upgrading").exists()


def test_an_upgrade_that_fails_puts_the_project_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _old_engine(tmp_path)
    before = migrate.schema_status(engine).current

    def broken(cfg, revision):  # noqa: ANN001, ANN202
        connection = cfg.attributes["connection"]
        connection.execute(text("DROP TABLE records"))
        connection.commit()
        raise RuntimeError("the migration broke")

    monkeypatch.setattr(migrate.command, "upgrade", broken)
    with pytest.raises(RuntimeError, match="the migration broke"):
        migrate.ensure_schema_current(engine)
    monkeypatch.undo()

    again = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    assert migrate.schema_status(again).current == before
    assert _word(tmp_path / "old.db") == "kept"
    assert not (tmp_path / "old.db.upgrading").exists()
    migrate.ensure_schema_current(again)
    assert migrate.pending_migrations(again) == []


def test_a_marker_left_after_a_finished_upgrade_puts_nothing_back(
    tmp_path: Path,
) -> None:
    """Work done since the upgrade is never replaced by the copy."""
    engine = _old_engine(tmp_path)
    migrate.ensure_schema_current(engine)
    with engine.connect() as connection:
        connection.execute(text("UPDATE keepsake SET word = 'newer work'"))
        connection.commit()
    [copy] = _copies(tmp_path)
    (tmp_path / "old.db.upgrading").write_text(
        f'{{"backup": "{copy.name}", "from": "x"}}', encoding="utf-8"
    )
    engine.dispose()

    reopened = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    migrate.ensure_schema_current(reopened)
    assert _word(tmp_path / "old.db") == "newer work"
    assert not (tmp_path / "old.db.upgrading").exists()


def test_a_project_used_since_a_stopped_upgrade_is_not_put_back(
    tmp_path: Path,
) -> None:
    """The upgrade was stopped before its first step, and the project went on
    being used in the older civex, which knows nothing of markers: the copy
    is days old, and the work since is kept."""
    engine = _old_engine(tmp_path)
    with engine.connect() as connection:
        upgrade_backup.take(connection, "from", to="to")
        connection.execute(
            text(
                "INSERT INTO audit_log (id, entity_type, entity_id, action, "
                "timestamp, local_seq) "
                "VALUES ('a1', 'record', 'r1', 'create', '2026-01-01', 1)"
            )
        )
        connection.execute(text("UPDATE keepsake SET word = 'days of work'"))
        connection.commit()
    engine.dispose()

    reopened = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    migrate.ensure_schema_current(reopened)
    assert migrate.pending_migrations(reopened) == []
    assert _word(tmp_path / "old.db") == "days of work"
    assert not (tmp_path / "old.db.upgrading").exists()
    assert len(_copies(tmp_path)) == 2  # the stale one is kept, and a new one made


def test_a_marker_whose_upgrade_was_reached_puts_nothing_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The marker could not be removed when the upgrade finished, and a later
    civex has newer migrations: not at its head, but past that upgrade."""
    engine = _old_engine(tmp_path)
    with engine.connect() as connection:
        upgrade_backup.take(
            connection, "older", to=migrate.schema_status(engine).current
        )
        connection.execute(text("UPDATE keepsake SET word = 'newer work'"))
        connection.commit()
    engine.dispose()

    reopened = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    migrate.ensure_schema_current(reopened)
    assert _word(tmp_path / "old.db") == "newer work"


def test_a_copy_that_cannot_be_put_back_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _old_engine(tmp_path)
    with engine.connect() as connection:
        upgrade_backup.take(connection, "from", to="to")
    engine.dispose()

    def busy(source: Path, target: Path) -> None:
        raise sqlite3.OperationalError("the database is in use by something else")

    monkeypatch.setattr(upgrade_backup, "_copy", busy)
    reopened = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with pytest.raises(upgrade_backup.RestoreFailed, match="could not be put back"):
        migrate.ensure_schema_current(reopened)
    assert (tmp_path / "old.db.upgrading").exists()  # tried again next time


def test_no_copy_means_no_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _old_engine(tmp_path)
    before = migrate.schema_status(engine).current

    def full(source, target):  # noqa: ANN001, ANN202
        raise OSError("No space left on device")

    monkeypatch.setattr(upgrade_backup, "_copy", full)
    with pytest.raises(upgrade_backup.BackupFailed, match="left as it was"):
        migrate.ensure_schema_current(engine)
    assert migrate.schema_status(engine).current == before
    assert not (tmp_path / "old.db.upgrading").exists()


def test_only_the_newest_copies_are_kept(tmp_path: Path) -> None:
    folder = tmp_path / "backups"
    folder.mkdir()
    for day in ("20260101", "20260102", "20260103"):
        (folder / f"before-upgrade-{day}-000000-a.db").write_bytes(b"")
    engine = _old_engine(tmp_path)
    migrate.ensure_schema_current(engine)
    names = [c.name for c in _copies(tmp_path)]
    assert len(names) == upgrade_backup.KEEP
    assert names[0].startswith("before-upgrade-20260103")
