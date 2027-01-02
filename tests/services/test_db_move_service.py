"""Moving a project to another database: the flow around the copy -- picking a
target, refusing a non-empty one, switching config only after a verified copy,
history, and undo. (The copy itself is tested in tests/db/test_move.py.)"""

from __future__ import annotations

import dataclasses
import os
import subprocess
import sys
import textwrap
import threading
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from civex.config import load_config, save_config
from civex.context import AppContext, build_local_context
from civex.db import move as engine_move
from civex.db.sqlite_url import sqlite_url
from civex.domain.exceptions import ProjectMovingError, ValidationError
from civex.services import db_move_service as svc
from civex.services import db_service


@pytest.fixture()
def project(ctx: AppContext, make_schema, make_collection, project_dir: Path):
    make_schema("patient", fields=[("name", "string")])
    make_collection("study")
    for i in range(12):
        ctx.record_svc.add("study", "patient", {"name": f"p{i}"})
    ctx.commit()
    return project_dir


def _target(tmp_path: Path, name: str = "moved.db") -> svc.TargetSpec:
    return svc.TargetSpec(kind="sqlite", path=str(tmp_path / name))


def test_a_move_copies_switches_and_records_itself(project: Path, tmp_path: Path):
    config = load_config()
    old_url = config.db.url
    old_file = Path(old_url.removeprefix("sqlite:///"))
    old_size = old_file.stat().st_size

    record = svc.run_move(config, _target(tmp_path))

    assert record.status == "done", record.error
    assert record.counts["records"] == 12
    assert load_config().db.url == sqlite_url(tmp_path / "moved.db")
    assert (tmp_path / "moved.db").exists()
    assert old_file.stat().st_size == old_size  # the original is never touched
    assert [m.id for m in svc.list_moves(load_config())] == [record.id]
    shown = svc.public(record)
    assert "from_url" not in shown and "to_url" not in shown


def test_preflight_describes_a_move_without_doing_anything(
    project: Path, tmp_path: Path
):
    config = load_config()
    before = config.db.url

    check = svc.preflight(config, _target(tmp_path))

    assert check.can_proceed and check.problems == []
    assert check.source.records == 12 and check.source.size_bytes
    assert check.target.rows == 0
    assert check.target_label == "SQLite file"
    assert not (tmp_path / "moved.db").exists()
    assert load_config().db.url == before
    assert svc.list_moves(config) == []


def test_a_target_that_already_has_data_is_refused(project: Path, tmp_path: Path):
    svc.run_move(load_config(), _target(tmp_path, "first.db"))
    # Now using first.db; try to move into the database we just left (full).
    config = load_config()
    old = Path(svc.list_moves(config)[0].from_url.removeprefix("sqlite:///"))

    check = svc.preflight(
        config, svc.TargetSpec(kind="postgres", url=f"sqlite:///{old}")
    )
    assert not check.can_proceed
    assert "isn't empty" in check.problems[0]
    with pytest.raises(ValidationError, match="isn't empty"):
        svc.run_move(config, svc.TargetSpec(kind="postgres", url=f"sqlite:///{old}"))
    assert load_config().db.url == sqlite_url(tmp_path / "first.db")


def test_moving_to_the_database_in_use_is_refused(project: Path):
    config = load_config()
    with pytest.raises(ValidationError, match="already in use"):
        svc.run_move(config, svc.TargetSpec(kind="postgres", url=config.db.url))


def test_a_failed_copy_changes_nothing(project: Path, tmp_path: Path, monkeypatch):
    config = load_config()
    before = config.db.url

    def boom(*a, **kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(engine_move, "copy_database", boom)
    record = svc.run_move(config, _target(tmp_path))

    assert record.status == "failed" and "disk full" in (record.error or "")
    assert load_config().db.url == before
    assert not (tmp_path / "moved.db").exists()  # no litter
    assert svc.list_moves(load_config())[0].status == "failed"


def test_a_copy_that_does_not_verify_is_not_switched_to(
    project: Path, tmp_path: Path, monkeypatch
):
    config = load_config()
    before = config.db.url
    monkeypatch.setattr(
        engine_move,
        "copy_database",
        lambda *a, **kw: engine_move.CopyResult(
            counts={},
            seconds=0.1,
            problems=["records: 12 rows in the original, 11 in the copy"],
        ),
    )

    record = svc.run_move(config, _target(tmp_path))

    assert record.status == "failed"
    assert record.problems and "nothing was switched" in (record.error or "")
    assert load_config().db.url == before


def test_cancelling_leaves_everything_as_it_was(project: Path, tmp_path: Path):
    config = load_config()
    before = config.db.url
    cancel = threading.Event()
    cancel.set()

    record = svc.run_move(config, _target(tmp_path), cancel=cancel)

    assert record.status == "cancelled"
    assert load_config().db.url == before
    assert not (tmp_path / "moved.db").exists()


def test_progress_reaches_the_caller(project: Path, tmp_path: Path):
    seen: list[engine_move.Progress] = []
    svc.run_move(
        load_config(),
        _target(tmp_path),
        progress=lambda p: seen.append(engine_move.Progress(**p.__dict__)),
    )
    assert {"copy", "verify", "finalize"} <= {p.phase for p in seen}


def test_revert_points_back_at_the_original(project: Path, tmp_path: Path):
    config = load_config()
    original = config.db.url
    record = svc.run_move(config, _target(tmp_path))

    reverted = svc.revert(load_config(), record.id)

    assert load_config().db.url == original
    assert reverted.reverted_at
    with pytest.raises(ValidationError, match="already reverted"):
        svc.revert(load_config(), record.id)


def test_revert_refuses_when_the_project_has_moved_on(project: Path, tmp_path: Path):
    first = svc.run_move(load_config(), _target(tmp_path, "a.db"))
    svc.run_move(load_config(), _target(tmp_path, "b.db"))

    with pytest.raises(ValidationError, match="no longer uses"):
        svc.revert(load_config(), first.id)


def test_only_one_move_runs_at_a_time(project: Path, tmp_path: Path):
    assert svc._active.acquire(blocking=False)
    try:
        with pytest.raises(ValidationError, match="already running"):
            svc.run_move(load_config(), _target(tmp_path))
    finally:
        svc._active.release()


def test_switching_to_an_empty_database_is_refused_while_data_would_be_left_behind(
    project: Path, tmp_path: Path
):
    """The failure that prompted all this: pointing a project at a fresh,
    empty database used to make its data silently vanish from the UI."""
    config = load_config()
    empty = tmp_path / "empty.db"
    engine = create_engine(f"sqlite:///{empty}")
    from civex.db.migrate import ensure_schema_current

    ensure_schema_current(engine)
    engine.dispose()

    with pytest.raises(ValidationError, match="12 records"):
        db_service.set_url(config, f"sqlite:///{empty}")
    assert load_config().db.url != f"sqlite:///{empty}"


def test_switching_is_allowed_when_nothing_would_be_left_behind(
    project: Path, tmp_path: Path
):
    # The destination has data of its own: that's "use an existing database".
    svc.run_move(load_config(), _target(tmp_path, "full.db"))
    config = load_config()
    full = config.db.url
    original = svc.list_moves(config)[0].from_url
    db_service.set_url(config, original)  # original is full too -> allowed
    assert load_config().db.url == original
    assert full != original


def test_postgres_url_is_built_and_escaped_from_fields():
    if db_service.detect_pg_driver() is None:
        pytest.skip("no PostgreSQL driver installed")
    url = svc.postgres_url(
        svc.TargetSpec(
            kind="postgres",
            host="db.example.org",
            port=5433,
            database="my db",
            user="ada",
            password="p@ss:w/rd",
        )
    )
    assert url.endswith("@db.example.org:5433/my%20db")
    assert "p%40ss%3Aw%2Frd" in url
    with pytest.raises(ValidationError, match="host and a database"):
        svc.postgres_url(svc.TargetSpec(kind="postgres"))


def test_a_move_keeps_which_copy_each_record_uses(
    ctx: AppContext, make_schema, make_collection, project_dir: Path, tmp_path: Path
):
    """`file_references.volume` (the copy each record's file points at) is
    local data like the inventory: moving the database carries it, so no
    record's file changes drive by being moved to another database."""
    make_schema("scan", fields=[("image", "file")])
    make_collection("study")
    ref = ctx.file_svc.store_bytes(b"pixels", "a.png")
    record = ctx.record_svc.add("study", "scan", {"image": ref.to_dict()})
    ctx.commit()
    before = ctx.file_svc._store.copies_used([record.id])
    assert before == {(record.id, ref.sha256): "default"}
    ctx.close()

    done = svc.run_move(load_config(), _target(tmp_path))

    assert done.status == "done", done.error
    moved = create_engine(sqlite_url(tmp_path / "moved.db"))
    with moved.connect() as conn:
        rows = conn.exec_driver_sql(
            "SELECT sha256, volume FROM file_references WHERE record_id IS NOT NULL"
        ).all()
    moved.dispose()
    assert rows == [(ref.sha256, "default")]


def test_the_indexes_are_built_in_the_background_after_a_switch(
    project: Path, tmp_path: Path, monkeypatch
):
    from civex.context import build_local_context
    from civex.services import index_jobs as jobs

    ctx = build_local_context(load_config())
    ctx.index_svc.set_indexed("patient", "name", True)
    jobs.run_upkeep(ctx)
    ctx.close()

    requested = []
    monkeypatch.setattr(jobs.IndexJobs, "running", property(lambda self: True))
    monkeypatch.setattr(jobs.index_jobs, "request", lambda: requested.append(True))
    record = svc.run_move(load_config(), _target(tmp_path))
    assert record.status == "done", record.error
    assert requested  # the server's thread was asked; the move didn't wait

    ctx = build_local_context(load_config())
    try:
        assert not ctx.index_svc.in_step()  # not copied
        assert jobs.run_upkeep(ctx).created  # what that thread does
        assert ctx.index_svc.in_step()
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# Work saved while a move runs
# ---------------------------------------------------------------------------

_PG_URL = os.environ.get("CIVEX_TEST_POSTGRES_URL")


@pytest.fixture()
def pg_url():
    """The URL of an empty database of its own on the scratch server."""
    if not _PG_URL:
        pytest.skip("set CIVEX_TEST_POSTGRES_URL to run")
    name = f"civex_move_{uuid.uuid4().hex[:12]}"
    admin = create_engine(_PG_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    yield _PG_URL.rsplit("/", 1)[0] + f"/{name}"
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin.dispose()


def _save(name: str) -> None:
    with build_local_context(load_config()) as ctx:
        ctx.record_svc.add("study", "patient", {"name": name})


def _names(url: str) -> set[str]:
    engine = create_engine(url)
    with engine.connect() as conn:
        found = conn.execute(text("SELECT data FROM records")).scalars().all()
    engine.dispose()
    import json

    return {
        value
        for data in found
        for value in (json.loads(data) if isinstance(data, str) else data).values()
    }


def _saving_during(outcome: dict[str, str]):
    """A progress callback that tries to save once, after the copy was compared
    with the original, when nothing but a refusal would notice."""

    def progress(p: engine_move.Progress) -> None:
        if p.phase == "finalize" and not outcome:
            began = time.monotonic()
            try:
                _save("during")
                outcome["said"] = "saved"
            except ProjectMovingError as e:
                outcome["said"] = str(e)
            assert time.monotonic() - began < 5  # at once, not after a wait

    return progress


@pytest.mark.parametrize("to", ["sqlite", "postgres"])
def test_nothing_is_saved_while_a_move_runs_and_all_is_well_after(
    to: str, project: Path, tmp_path: Path, request: pytest.FixtureRequest
):
    spec = _target(tmp_path)
    if to == "postgres":
        spec = svc.TargetSpec(kind="postgres", url=request.getfixturevalue("pg_url"))
    outcome: dict[str, str] = {}

    record = svc.run_move(load_config(), spec, progress=_saving_during(outcome))

    assert record.status == "done", record.error
    assert "being moved to another database" in outcome["said"]
    _save("after")
    assert "after" in _names(load_config().db.url)
    assert "during" not in _names(record.from_url) | _names(record.to_url)
    # What was saved after is the newest in history, and is shown first.
    with build_local_context(load_config()) as ctx:
        newest = ctx._session.execute(
            text("SELECT local_seq FROM audit_log ORDER BY timestamp DESC LIMIT 1")
        ).scalar_one()
        assert newest == ctx.audit_svc.history_head()


@pytest.mark.parametrize("how", ["failed", "cancelled"])
def test_a_move_that_ends_early_leaves_the_project_writable_where_it_was(
    how: str, project: Path, tmp_path: Path, monkeypatch
):
    before, outcome, cancel = load_config().db.url, {}, threading.Event()
    save_during = _saving_during(outcome)

    def progress(p: engine_move.Progress) -> None:
        save_during(p)
        if p.phase == "finalize":
            if how == "failed":
                raise RuntimeError("disk full")
            cancel.set()

    record = svc.run_move(load_config(), _target(tmp_path), progress, cancel)

    assert record.status == how
    assert outcome["said"] != "saved"
    assert load_config().db.url == before
    _save("after")
    assert "after" in _names(before)


def test_a_save_that_ends_after_the_switch_is_refused_not_left_behind(
    project: Path, tmp_path: Path
):
    """A long piece of work that opened the project before a move and saves
    after it would save into the database the project no longer uses."""
    late = build_local_context(load_config())
    late.record_svc.find("study", "patient")
    late.rollback()
    record = svc.run_move(load_config(), _target(tmp_path))
    assert record.status == "done", record.error

    late.record_svc.add("study", "patient", {"name": "late"})
    with pytest.raises(ProjectMovingError, match="switched to another database"):
        late.commit()
    late.rollback()
    late.record_svc.find("study", "patient")
    late.commit()  # reading is still allowed: nothing would be lost
    late.close()

    assert "late" not in _names(record.from_url)


@pytest.mark.parametrize("to", ["sqlite", "postgres"])
def test_another_process_saving_during_a_move_is_told_not_ignored(
    to: str, project: Path, tmp_path: Path, request: pytest.FixtureRequest
):
    """The other process begins its save while the copy is made, waits for the
    database, and gets its turn once the project has been switched."""
    if to == "postgres":  # move there first, so the move under test leaves it
        first = svc.TargetSpec(kind="postgres", url=request.getfixturevalue("pg_url"))
        assert svc.run_move(load_config(), first).status == "done"
    script = tmp_path / "other.py"
    script.write_text(
        textwrap.dedent(
            """
            import sys, civex
            from civex.domain.exceptions import ProjectMovingError
            ctx = civex.open(sys.argv[1])
            print("saving", flush=True)
            try:
                ctx.record_svc.add("study", "patient", {"name": "other"})
                ctx.commit()
                print("saved")
            except ProjectMovingError as e:
                print("refused:", e)
            """
        )
    )
    other: list[subprocess.Popen] = []

    def progress(p: engine_move.Progress) -> None:
        if p.phase == "finalize" and not other:
            other.append(
                subprocess.Popen(
                    [sys.executable, str(script), str(project)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
            )
            assert other[0].stdout is not None
            assert other[0].stdout.readline().strip() == "saving"
            time.sleep(1.0)  # it is waiting for the database by now
            assert other[0].poll() is None

    record = svc.run_move(load_config(), _target(tmp_path), progress=progress)
    said = other[0].communicate(timeout=60)[0]

    assert record.status == "done", record.error
    assert "refused: This project was switched to another database" in said
    assert "other" not in _names(record.from_url) | _names(record.to_url)


def test_settings_changed_during_a_move_are_kept(project: Path, tmp_path: Path):
    def progress(p: engine_move.Progress) -> None:
        if p.phase == "verify":
            config = load_config()
            config.db.indexed_fields = ["a-field"]
            save_config(config)

    record = svc.run_move(load_config(), _target(tmp_path), progress=progress)

    assert record.status == "done", record.error
    assert load_config().db.url == sqlite_url(tmp_path / "moved.db")
    assert load_config().db.indexed_fields == ["a-field"]


def test_a_project_pointed_elsewhere_during_a_move_is_not_switched(
    project: Path, tmp_path: Path
):
    elsewhere = sqlite_url(tmp_path / "elsewhere.db")

    def progress(p: engine_move.Progress) -> None:
        if p.phase == "verify":
            config = load_config()
            config.db = dataclasses.replace(config.db, url=elsewhere)
            save_config(config)

    record = svc.run_move(load_config(), _target(tmp_path), progress=progress)

    assert record.status == "failed" and "another database" in (record.error or "")
    assert load_config().db.url == elsewhere


def test_a_run_still_going_is_warned_about(project: Path, tmp_path: Path):
    config = load_config()
    assert svc.preflight(config, _target(tmp_path)).warnings == []
    engine = create_engine(config.db.url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO workflow_jobs (id, workflow_name, trigger, status, "
                "created_at) VALUES (:i, 'tidy', 'manual', 'running', '2026-01-01')"
            ),
            {"i": uuid.uuid4().hex},
        )
    engine.dispose()

    check = svc.preflight(config, _target(tmp_path))

    assert check.can_proceed  # a run that died keeps saying so: not a refusal
    assert "1 workflow run is still running" in check.warnings[0]
