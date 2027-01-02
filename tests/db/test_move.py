"""Copying a whole civex database from one engine to another.

SQLite -> SQLite runs everywhere; the PostgreSQL round trip needs
CIVEX_TEST_POSTGRES_URL (a scratch database, see test_search_vector_trigger.py)
and is skipped otherwise.
"""

from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from civex.context import AppContext
from civex.db import field_indexes
from civex.db.engine import enable_sqlite_foreign_keys
from civex.db.migrate import ensure_schema_current
from civex.db.models import AiUsageEvent, AuditLog, Record
from civex.db.move import (
    MoveCancelled,
    Progress,
    SourceChanged,
    SourceInUse,
    app_tables,
    copy_database,
    is_empty,
    row_counts,
)

_PG_URL = os.environ.get("CIVEX_TEST_POSTGRES_URL")


def _sqlite(path: Path) -> Engine:
    engine = enable_sqlite_foreign_keys(create_engine(f"sqlite:///{path}"))
    ensure_schema_current(engine)
    return engine


@pytest.fixture()
def populated(ctx: AppContext, make_schema, make_collection) -> Engine:
    """A source database with a three-level schema hierarchy, references, a
    reference list and datetimes -- everything a copy has to carry."""
    make_schema("patient", fields=[("name", "string")])
    make_schema("encounter", fields=[("seen", "datetime"), ("who", "reference")])
    make_schema("cohort", fields=[("members", "reference_list")])
    make_schema("recording", fields=[("rate", "integer")], parent="encounter")
    make_schema("selection", fields=[("label", "string")], parent="recording")
    make_schema("scan", fields=[("doc", "file")])
    make_collection("study")
    patients = [
        ctx.record_svc.add("study", "patient", {"name": f"p{i}"}).id for i in range(30)
    ]
    for i in range(10):
        enc = ctx.record_svc.add(
            "study",
            "encounter",
            {"seen": "2024-03-01T10:00:00+00:00", "who": str(patients[i])},
        )
        rec = ctx.record_svc.add(
            "study", "recording", {"rate": 48000 + i}, parent_record_id=str(enc.id)
        )
        for j in range(3):
            ctx.record_svc.add(
                "study", "selection", {"label": f"s{j}"}, parent_record_id=str(rec.id)
            )
    # A batch with an audit row in it, so the move is tried against both.
    with ctx.history_svc.batch("import", "cohorts.csv"):
        ctx.record_svc.add(
            "study", "cohort", {"members": [str(p) for p in patients[:5]]}
        )

    # The remaining tables, so a copy is checked against every one of them.
    ctx.view_svc.create("patient", "everyone", columns=["name"])
    # Exports saved with a schema: one naming a holder (a second foreign key to
    # schemas) with fields and a layout, one with none (a NULL there).
    ctx.export_def_svc.create(
        "scan", "docs", holder="scan", fields=["doc"], files_layout="flat"
    )
    ctx.export_def_svc.create("scan", "everything")
    stored = ctx.file_svc.store_bytes(b"hello", "hello.txt")
    ctx.record_svc.add("study", "scan", {"doc": stored.to_dict()})
    job = ctx.job_svc.enqueue_manual("noop", ctx.record_svc.find("study", "patient")[0])
    ctx.commit()
    ctx.job_svc.mark_completed(
        job.id,
        step_executions=[
            {
                "step_id": "a",
                "plugin": "civex.noop",
                "status": "completed",
                "duration_seconds": 0.1,
            }
        ],
        affected_records=[
            {
                "record_id": str(patients[0]),
                "schema_name": "patient",
                "action": "updated",
            }
        ],
    )
    ctx._session.add(
        AiUsageEvent(provider="anthropic", model="m", input_tokens=1, output_tokens=2)
    )
    # A file of a tracked drive (this computer's own index).
    from civex.db.models import TrackedFile

    ctx._session.add(
        TrackedFile(
            volume="tracked-usb",
            path="survey/a.tif",
            sha256="ab" * 32,
            size=3,
            mtime_ns=1_700_000_000_000_000_000,
            state="ok",
        )
    )
    _add_storage_transfer(ctx)
    _add_sync_state(ctx)
    ctx.dashboard_svc.add(widget="storage")
    ctx.note_svc.add(str(patients[0]), "a note")
    # A release, which owns its bundle and the scan's file (a third owner of
    # file_references), made from the project's citation.
    ctx.release_svc.update_project_citation(
        {"creators": [{"given": "A.", "family": "Person"}]}
    )
    ctx.release_svc.create("v1", "A release")
    ctx.commit()
    # A release taken but not made yet: its copied records and the file they
    # cite.
    ctx.release_svc.capture()
    # A field index, which no migration makes: the copy leaves it out (it is
    # this computer's choice, built in the background after a switch).
    ctx.index_svc.set_indexed("patient", "name", True)
    ctx.index_svc.reconcile()
    ctx.commit()
    return ctx._session.get_bind()  # type: ignore[return-value]


def _field_indexes(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        return field_indexes.existing(conn)


def _add_sync_state(ctx: AppContext) -> None:
    """A device, a settled change in the ledger and a conflict, so the sync
    tables (and the project id, which moves with the data) are compared too."""
    import uuid

    from civex.db.models import EntityDeparture, EntityVersion
    from civex.domain.sync import OpResult, SyncEntry

    from civex import keys

    _, invite = ctx.device_keys.invite("laptop")
    ctx.device_keys.join(
        invite, str(uuid.uuid4()), keys.public_of(keys.new_private_key())
    )
    ctx.device_keys.invite("phone")  # one still waiting
    # A device asking to join without an invite, waiting to be approved.
    ctx.device_keys.request_login(
        str(uuid.uuid4()), keys.public_of(keys.new_private_key())
    )
    ctx.device_keys.allow_publish("laptop", True)
    # A shared workflow in the library (its lists are JSON columns).
    from civex.domain.library import LibraryItemDTO

    shared = LibraryItemDTO.of(
        "workflow", "tidy", "format: 2\nname: tidy\nsteps:\n  - id: a\n    run: echo\n"
    )
    ctx.library_svc.accept(None, [shared])
    # The version that runs, and its History (a version chosen, then on).
    ctx.library_svc.use_version("tidy", 1, "alice", enabled=True)
    record = ctx.record_svc.find("study", "patient")[0]
    op = SyncEntry(
        id=uuid.uuid4(),
        action="update",
        entity_type="record",
        entity_id=record.id,
        old_data=None,
        new_data={},
        timestamp="2024-01-01T00:00:00+00:00",
    )
    ctx.sync_repo.save_op(op, OpResult(op_id=op.id, status="applied"), None, "laptop")
    ctx.sync_repo.add_conflict(
        kind="conflict",
        entity_type="record",
        entity_id=record.id,
        field="name",
        yours="a",
        theirs="b",
        op_id=None,
        device_name="laptop",
        message=None,
    )
    ctx.sync_repo.confirm_on_server(["ab" * 32])  # a file the server said it has
    ctx.sync_repo.note_server_lacks(["cd" * 32])  # one it said it hasn't got
    ctx.sync_repo.ignore_missing(["ef" * 32])  # a lost file chosen to be ignored
    ctx.sync_repo.note_seed_acked([uuid.uuid4()], 7)  # a first-upload change answered
    # What an authority keeps of each thing's latest change.
    gone, left = uuid.uuid4(), uuid.uuid4()
    ctx._session.add(
        EntityVersion(
            id=gone, kind="record", first_seq=1, last_seq=2, gone=True, was_in=left
        )
    )
    ctx._session.add(EntityDeparture(record_id=gone, dataset_id=left, seq=2))


def _add_storage_transfer(ctx: AppContext) -> None:
    """A finished transfer with everything a real one carries (its plan, a
    failure, a frozen source), so each JSON column is compared after a move."""
    import uuid
    from datetime import datetime, timezone

    from civex.domain.transfers import (
        TargetShare,
        TransferFailure,
        TransferPlan,
        TransferProgress,
        TransferRecord,
        TransferSpec,
    )
    from civex.repositories.local.transfer_repo import LocalTransferRepository

    now = datetime.now(timezone.utc)
    LocalTransferRepository(ctx._session).create(
        TransferRecord(
            id=str(uuid.uuid4()),
            kind="drain",
            status="completed",
            spec=TransferSpec(kind="drain", sources=["default"], targets=["archive"]),
            plan=TransferPlan(
                files=3,
                bytes=3000,
                targets=[TargetShare("archive", 3, 3000, 10**9)],
                warnings=["a warning"],
            ),
            progress=TransferProgress(
                files_total=3,
                files_done=2,
                files_failed=1,
                bytes_total=3000,
                bytes_done=2000,
                message="Finished",
            ),
            failures=[TransferFailure("ab" * 32, "default", "it is corrupt")],
            failures_total=1,
            control="pause",
            frozen={"default": "active"},
            created_at=now,
            started_at=now,
            finished_at=now,
        )
    )


def _table_dump(engine: Engine, table) -> list[str]:
    """Every row of a table (derived columns aside), comparable across engines."""
    from civex.db.move import SKIP_COLUMNS

    import json

    def canon(value):
        # JSONB doesn't keep key order; the data is the same either way.
        if isinstance(value, (dict, list)):
            return json.dumps(value, sort_keys=True, default=str)
        return value

    cols = [c for c in table.columns if c.name not in SKIP_COLUMNS]
    with engine.connect() as conn:
        return sorted(
            repr(tuple(canon(v) for v in r)) for r in conn.execute(select(*cols)).all()
        )


def _assert_same_data(a: Engine, b: Engine) -> None:
    for table in app_tables(a):
        assert _table_dump(a, table) == _table_dump(b, table), f"{table.name} differs"


def _records(engine: Engine) -> dict:
    with engine.connect() as conn:
        return {
            r.id: (r.dataset_id, r.schema_id, r.parent_record_id, r.data, r.created_at)
            for r in conn.execute(
                select(
                    Record.id,
                    Record.dataset_id,
                    Record.schema_id,
                    Record.parent_record_id,
                    Record.data,
                    Record.created_at,
                )
            )
        }


def test_copy_carries_every_row_and_verifies(populated: Engine, tmp_path: Path):
    target = _sqlite(tmp_path / "target.db")
    assert is_empty(target)

    result = copy_database(populated, target)

    assert result.verified, result.problems
    assert row_counts(target) == row_counts(populated)
    assert not is_empty(target)
    assert _records(target) == _records(populated)
    # Field indexes aren't copied: building them on a big table takes minutes,
    # and the move would wait; the switched-to database gets them built in
    # the background (tests/services/test_db_move_service.py).
    assert _field_indexes(populated) != set()
    assert _field_indexes(target) == set()
    # Rows derived from data come across too, not re-derived or dropped.
    assert (
        result.counts["record_references"]
        == row_counts(populated)["record_references"]
        > 0
    )


def test_progress_reports_rows_and_phases(populated: Engine, tmp_path: Path):
    seen: list[Progress] = []
    copy_database(
        populated,
        _sqlite(tmp_path / "t.db"),
        progress=lambda p: seen.append(Progress(**p.__dict__)),
    )

    assert [p.phase for p in seen][0] == "copy"
    assert {"copy", "verify", "finalize"} <= {p.phase for p in seen}
    last_copy = [p for p in seen if p.phase == "copy"][-1]
    assert last_copy.rows_done == last_copy.rows_total > 0
    assert last_copy.tables_done == last_copy.tables_total
    assert "records" in {p.table for p in seen}


def test_a_failed_copy_leaves_the_target_empty(
    populated: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import civex.db.move as move

    target = _sqlite(tmp_path / "t.db")
    real = move._copy_table
    calls = {"n": 0}

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 5:
            raise RuntimeError("disk on fire")
        return real(*a, **kw)

    monkeypatch.setattr(move, "_copy_table", flaky)
    with pytest.raises(RuntimeError, match="disk on fire"):
        copy_database(populated, target)

    assert is_empty(target)  # nothing half-copied to clean up


def test_cancel_stops_the_copy_and_leaves_the_target_empty(
    populated: Engine, tmp_path: Path
):
    target = _sqlite(tmp_path / "t.db")
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(MoveCancelled):
        copy_database(populated, target, cancel=cancel)

    assert is_empty(target)


def _spoiling(monkeypatch: pytest.MonkeyPatch, sql: str):
    """A progress callback that changes the copy, before it is checked, through
    the copy's own transaction (nobody else can see it until it is kept)."""
    import civex.db.move as move

    copies = []
    real = move._copy_table

    def noting(src, dst, *rest):
        copies[:] = [dst]
        return real(src, dst, *rest)

    monkeypatch.setattr(move, "_copy_table", noting)

    def spoil(p: Progress) -> None:
        if p.phase == "verify":
            copies[0].execute(text(sql))

    return spoil


def test_verification_catches_a_copy_that_does_not_match(
    populated: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    target = _sqlite(tmp_path / "t.db")
    lose_a_record = _spoiling(
        monkeypatch,
        "DELETE FROM records WHERE id = (SELECT id FROM records "
        "WHERE parent_record_id IS NOT NULL AND id NOT IN "
        "(SELECT parent_record_id FROM records "
        "WHERE parent_record_id IS NOT NULL) LIMIT 1)",
    )

    result = copy_database(populated, target, progress=lose_a_record)

    assert not result.verified
    assert any("records" in p for p in result.problems)
    assert is_empty(target)  # a copy that isn't right is not kept


def test_verification_catches_a_changed_value(
    populated: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    target = _sqlite(tmp_path / "t.db")
    corrupt = _spoiling(monkeypatch, "UPDATE records SET data = '{}'")
    switched: list[bool] = []

    result = copy_database(
        populated,
        target,
        progress=corrupt,
        sample=1000,
        switch=lambda: switched.append(True),
    )

    assert not result.verified and not switched
    assert any("differs" in p for p in result.problems)


def test_memory_stays_flat_however_large_the_database(tmp_path: Path):
    """Rows are streamed and written in capped batches, so peak memory is a
    few batches' worth -- not the size of the data being moved."""
    import tracemalloc
    import uuid
    from datetime import datetime, timezone

    from civex.db.models import Dataset, Schema

    source = _sqlite(tmp_path / "big.db")
    now = datetime.now(timezone.utc)
    ds, sch = Dataset(name="d"), Schema(name="s")
    with source.begin() as conn:
        conn.execute(
            Dataset.__table__.insert(),
            [
                {
                    "id": (d := uuid.uuid4()),
                    "name": "d",
                    "created_at": now,
                    "scope": "local",
                }
            ],
        )
        conn.execute(
            Schema.__table__.insert(),
            [
                {
                    "id": (s_ := uuid.uuid4()),
                    "name": "s",
                    "created_at": now,
                }
            ],
        )
        blob = "x" * 3000  # ~3 KB of JSON per record
        for start in range(0, 24_000, 2000):
            conn.execute(
                Record.__table__.insert(),
                [
                    {
                        "id": uuid.uuid4(),
                        "dataset_id": d,
                        "schema_id": s_,
                        "data": {"k": blob, "n": i},
                        "created_at": now,
                        "updated_at": now,
                    }
                    for i in range(start, start + 2000)
                ],
            )
    data_bytes = 24_000 * 3000  # ~72 MB, which must never all be held at once

    target = _sqlite(tmp_path / "copy.db")
    tracemalloc.start()
    result = copy_database(source, target, sample=10)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert result.verified, result.problems
    assert row_counts(target)["records"] == 24_000
    assert peak < data_bytes / 2, (
        f"peak {peak / 1e6:.0f} MB for {data_bytes / 1e6:.0f} MB of data"
    )


def test_tables_are_copied_parents_first(populated: Engine, tmp_path: Path):
    """The target enforces foreign keys, so a child row landing before its
    parent would have failed the copy outright."""
    target = _sqlite(tmp_path / "t.db")
    names = [t.name for t in app_tables(target)]
    assert names.index("schemas") < names.index("records")
    assert names.index("datasets") < names.index("records")
    assert copy_database(populated, target).verified


@pytest.fixture()
def pg_new():
    """Makes databases of their own on the scratch server, so another test
    writing to the shared one at the same moment can't add rows to the copy."""
    assert _PG_URL
    admin = create_engine(_PG_URL, isolation_level="AUTOCOMMIT")
    made: list[Engine] = []

    def new() -> Engine:
        name = f"civex_move_{uuid.uuid4().hex[:12]}"
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
        made.append(create_engine(_PG_URL.rsplit("/", 1)[0] + f"/{name}"))
        return made[-1]

    try:
        yield new
    finally:
        for pg in made:
            pg.dispose()
            with admin.connect() as conn:
                conn.execute(text(f'DROP DATABASE "{pg.url.database}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture()
def pg_target(pg_new) -> Engine:
    return pg_new()


@pytest.mark.skipif(not _PG_URL, reason="set CIVEX_TEST_POSTGRES_URL to run")
def test_round_trip_through_postgres(
    populated: Engine, pg_target: Engine, tmp_path: Path
):
    pg = pg_target
    ensure_schema_current(pg)

    to_pg = copy_database(populated, pg)
    assert to_pg.verified, to_pg.problems
    assert row_counts(pg) == row_counts(populated)
    with pg.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM records WHERE search_vector IS NOT NULL")
            ).scalar_one()
            > 0
        )  # the trigger filled it; the copy didn't try to

    back = _sqlite(tmp_path / "back.db")
    to_sqlite = copy_database(pg, back)
    assert to_sqlite.verified, to_sqlite.problems
    assert _records(back) == _records(populated)
    assert _field_indexes(pg) == _field_indexes(back) == set()
    _assert_same_data(populated, pg)  # every table, both directions
    _assert_same_data(populated, back)


# ---------------------------------------------------------------------------
# History is numbered on from where it was, and nothing is left behind
# ---------------------------------------------------------------------------

_NEEDS_PG = pytest.mark.skipif(not _PG_URL, reason="set CIVEX_TEST_POSTGRES_URL to run")
_KINDS = ["sqlite", pytest.param("postgres", marks=_NEEDS_PG)]
_DIRECTIONS = [
    ("sqlite", "sqlite"),
    pytest.param(("sqlite", "postgres"), marks=_NEEDS_PG),
    pytest.param(("postgres", "sqlite"), marks=_NEEDS_PG),
    pytest.param(("postgres", "postgres"), marks=_NEEDS_PG),
]


@pytest.fixture()
def new_database(request: pytest.FixtureRequest, tmp_path: Path):
    def make(kind: str) -> Engine:
        if kind == "sqlite":
            return _sqlite(tmp_path / f"{uuid.uuid4().hex}.db")
        engine = request.getfixturevalue("pg_new")()
        ensure_schema_current(engine)
        return engine

    return make


@pytest.fixture()
def source_of(populated: Engine, new_database):
    """The populated database, as one of a kind."""

    def make(kind: str) -> Engine:
        if kind == "sqlite":
            return populated
        engine = new_database(kind)
        assert copy_database(populated, engine).verified
        return engine

    return make


def _write(engine: Engine, n: int = 1) -> list[int]:
    """Write history as civex does, unnumbered; what the database numbered it."""
    from datetime import datetime, timezone

    log = AuditLog.__table__
    ids = [uuid.uuid4() for _ in range(n)]
    with engine.begin() as conn:
        for i in ids:
            conn.execute(
                log.insert().values(
                    id=i,
                    action="update",
                    entity_type="record",
                    entity_id=uuid.uuid4(),
                    timestamp=datetime.now(timezone.utc),
                )
            )
        return [
            conn.execute(select(log.c.local_seq).where(log.c.id == i)).scalar_one()
            for i in ids
        ]


def _numbers(engine: Engine) -> list[int | None]:
    with engine.connect() as conn:
        return list(conn.scalars(select(AuditLog.local_seq)))


@pytest.mark.parametrize("pruned", [False, True], ids=["whole", "pruned"])
@pytest.mark.parametrize("kinds", _DIRECTIONS, ids="-to-".join)
def test_history_after_a_move_is_numbered_after_what_came_before(
    kinds: tuple[str, str], pruned: bool, source_of, new_database
):
    source, target = source_of(kinds[0]), new_database(kinds[1])
    with source.begin() as conn:
        top = conn.scalar(text("SELECT max(local_seq) FROM audit_log"))
        if pruned:  # retention took the older half away
            conn.execute(
                text("DELETE FROM audit_log WHERE local_seq <= :n"), {"n": top // 2}
            )
        # The oldest entries, from before there were numbers, have none.
        conn.execute(
            text(
                "UPDATE audit_log SET local_seq = NULL WHERE local_seq IN "
                "(SELECT local_seq FROM audit_log ORDER BY local_seq LIMIT 2)"
            )
        )
    before = _numbers(source)
    assert before.count(None) == 2

    assert copy_database(source, target).verified

    assert sorted(map(str, _numbers(target))) == sorted(map(str, before))
    new = _write(target, 3)
    assert new == sorted(set(new)) and new[0] > top
    assert _write(source, 1)[0] > top  # the original goes on as it did


@pytest.mark.parametrize("kinds", _DIRECTIONS, ids="-to-".join)
def test_nobody_can_write_to_the_source_until_the_switch_is_made(
    kinds: tuple[str, str], source_of, new_database
):
    """Tried from a connection of its own, as another process would, at every
    step of the move and inside the switch itself."""
    source, target = source_of(kinds[0]), new_database(kinds[1])
    args = {"timeout": 0} if kinds[0] == "sqlite" else {}
    other = create_engine(source.url, connect_args=args)
    tried: list[str] = []

    def another_saves(when: str) -> None:
        # Not in history, so only the lock can hold it back.
        with other.connect() as conn:
            if kinds[0] == "postgres":
                conn.execute(text("SET LOCAL lock_timeout = '50ms'"))
            with pytest.raises(OperationalError):
                conn.execute(text("UPDATE workflow_jobs SET error = 'changed'"))
            conn.rollback()
            assert conn.scalar(text("SELECT count(*) FROM records"))  # reading goes on
        tried.append(when)

    def progress(p: Progress) -> None:
        if p.rows_total:
            another_saves(p.phase)

    result = copy_database(
        source, target, progress=progress, switch=lambda: another_saves("switch")
    )

    assert result.verified
    assert set(tried) == {"copy", "verify", "finalize", "switch"}
    assert tried[-1] == "switch"
    with other.begin() as conn:  # let go of afterwards
        conn.execute(text("UPDATE workflow_jobs SET error = 'changed'"))
    other.dispose()


@pytest.mark.parametrize("phase", ["copy", "finalize"])
@pytest.mark.parametrize("kind", _KINDS)
def test_a_write_the_lock_did_not_stop_fails_the_move(
    kind: str,
    phase: str,
    source_of,
    new_database,
    monkeypatch: pytest.MonkeyPatch,
):
    """A drive that doesn't keep locks: what was written is noticed, though no
    count of records says so, and the project isn't switched."""
    import civex.db.move as move
    from contextlib import contextmanager

    @contextmanager
    def no_lock(source, tables):
        with source.connect() as conn:
            if kind == "postgres":
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            yield conn
            conn.rollback()

    source, target = source_of(kind), new_database("sqlite")
    monkeypatch.setattr(move, "_holding_writes", no_lock)
    done: list[bool] = []
    switched: list[bool] = []

    def progress(p: Progress) -> None:
        if p.phase == phase and p.rows_total and not done:
            done.append(True)
            if kind == "postgres":
                _write(source)
            else:  # SQLite notices what leaves no history too
                with source.begin() as conn:
                    conn.execute(text("UPDATE workflow_jobs SET error = 'changed'"))

    with pytest.raises(SourceChanged, match="Nothing is lost"):
        copy_database(
            source, target, progress=progress, switch=lambda: switched.append(True)
        )

    assert done and not switched
    assert is_empty(target)


@pytest.mark.parametrize("kind", _KINDS)
def test_a_save_under_way_is_waited_for_and_then_the_move_gives_up(
    kind: str, source_of, new_database, monkeypatch: pytest.MonkeyPatch
):
    import civex.db.move as move

    monkeypatch.setattr(move, "LOCK_WAIT_SECONDS", 1)
    source, target = source_of(kind), new_database("sqlite")
    with source.connect() as saving:
        saving.execute(text("UPDATE workflow_jobs SET error = 'changed'"))
        with pytest.raises(SourceInUse, match="still saving"):
            copy_database(source, target)
        saving.commit()
    assert is_empty(target)
    assert copy_database(source, target).verified
    with target.connect() as conn:  # what was being saved is in the copy
        assert set(conn.scalars(text("SELECT error FROM workflow_jobs"))) == {"changed"}


def test_a_cancel_while_the_copy_is_checked_still_cancels(
    populated: Engine, tmp_path: Path
):
    target, cancel = _sqlite(tmp_path / "t.db"), threading.Event()
    switched: list[bool] = []

    def progress(p: Progress) -> None:
        if p.phase == "finalize":
            cancel.set()

    with pytest.raises(MoveCancelled):
        copy_database(
            populated,
            target,
            progress=progress,
            cancel=cancel,
            switch=lambda: switched.append(True),
        )
    assert is_empty(target) and not switched
    assert _write(target) == [1]  # and it numbers history as a new one does


# ---------------------------------------------------------------------------
# Guards against the copier drifting from the schema as civex evolves.
#
# The copier is generic -- it walks `Base.metadata` -- so a new table or column
# is picked up on its own. What these tests add is that a *new* table can't go
# unexercised, and that anything needing special handling gets noticed.
# ---------------------------------------------------------------------------

# Tables the realistic fixture above leaves empty. Adding a table to civex means
# either populating it in `populated` (preferred: then every column of it is
# compared after a copy) or listing it here on purpose.
UNPOPULATED: set[str] = {
    "job_warnings",  # a run's warnings: written by runs, not by this fixture
}


def test_every_table_is_populated_by_the_fixture_or_excluded_on_purpose(
    populated: Engine,
):
    empty = {name for name, n in row_counts(populated).items() if n == 0}
    assert empty <= UNPOPULATED, (
        f"{sorted(empty - UNPOPULATED)} have no rows in the `populated` fixture, so a "
        "database move is never tested against them. Populate them there (or add "
        "them to UNPOPULATED, knowingly)."
    )
    assert UNPOPULATED <= set(row_counts(populated)), "stale name in UNPOPULATED"


def test_every_row_of_every_table_survives_a_copy(populated: Engine, tmp_path: Path):
    """Not just records: every column of every table is compared, so a new
    column that doesn't survive the trip fails here."""
    target = _sqlite(tmp_path / "t.db")
    assert copy_database(populated, target).verified
    _assert_same_data(populated, target)


def test_the_set_of_self_referencing_foreign_keys_is_the_one_the_copier_orders():
    """Rows that point at other rows of their own table must be inserted
    parents-first. `_copy_table` does that for exactly these two; a new
    self-referencing table needs the same treatment, so this fails to say so."""
    from sqlalchemy import ForeignKeyConstraint

    from civex.db.models import Base

    found = set()
    for table in Base.metadata.tables.values():
        for fk in table.constraints:
            if isinstance(fk, ForeignKeyConstraint) and fk.referred_table is table:
                found.add(table.name)
    assert found == {"schemas", "records"}, (
        f"self-referencing tables are now {sorted(found)}: teach "
        "civex.db.move._copy_table to insert their parents first"
    )


def test_no_table_dependency_cycles():
    """`sorted_tables` can't order a cycle (it warns and guesses), and the
    copier relies on that order."""
    import warnings

    from civex.db.models import Base

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        Base.metadata.sorted_tables
