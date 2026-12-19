"""A release's capture on PostgreSQL: one snapshot of the database whatever is
committed while it is taken, and a table rebuilt meanwhile (records laid out
in partitions) waits for it rather than being swapped under it. Runs only
when CIVEX_TEST_POSTGRES_URL is set."""

from __future__ import annotations

import os
import threading
import uuid

import pytest
from sqlalchemy import create_engine, text

from civex.config import ENV_RECORDS, load_config
from civex.context import build_local_context
from civex.db.migrate import convert_records_partitions, records_partitioning
from civex.domain.query import RecordQuery
from civex.project import scaffold_project
from civex.repositories.local.release_capture_repo import (
    LocalReleaseCaptureRepository,
)

_SERVER = os.environ.get("CIVEX_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not _SERVER, reason="CIVEX_TEST_POSTGRES_URL not set")


def _open(root):
    previous = os.getcwd()
    os.chdir(root)
    try:
        return build_local_context(load_config())
    finally:
        os.chdir(previous)


@pytest.fixture()
def project(tmp_path, monkeypatch):
    # A plain records table, so a conversion can run during a capture.
    monkeypatch.setenv(ENV_RECORDS, "1")
    name = f"civex_{uuid.uuid4().hex[:12]}"
    admin = create_engine(_SERVER, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = _SERVER.rsplit("/", 1)[0] + f"/{name}"
    root = tmp_path / "p"
    scaffold_project(root, db_url=url)
    ctx = _open(root)
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "name", "string")
    ctx.collection_svc.create("north")
    for k in range(50):
        ctx.record_svc.add("north", "site", {"name": f"S{k}"})
    ctx.commit()
    yield root, ctx, url
    ctx.close()
    ctx._session.get_bind().dispose()
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin.dispose()


def test_a_capture_reads_one_moment(project, monkeypatch):
    root, ctx, _ = project
    before = ctx.release_svc.create("before", "t")
    ctx.commit()
    seen: dict[str, str] = {}
    original = LocalReleaseCaptureRepository.copy_collections

    def meanwhile(self, capture_id, dataset_ids):
        seen["isolation"] = self._s.execute(text("SHOW transaction_isolation")).scalar()
        other = _open(root)
        try:
            # Committed after the capture's snapshot began, before it copies.
            other.record_svc.add("north", "site", {"name": "late"})
            first = other.record_svc.query_records(
                RecordQuery(collection="north"), limit=1
            )[0]
            other.record_svc.update(str(first.id), {"name": "changed"})
            other.schema_svc.add_field("site", "extra", "string")
            other.commit()
        finally:
            other.close()
        return original(self, capture_id, dataset_ids)

    monkeypatch.setattr(LocalReleaseCaptureRepository, "copy_collections", meanwhile)
    taken = ctx.release_svc.capture()
    monkeypatch.undo()
    assert seen["isolation"] == "repeatable read"
    assert taken.records == 50
    made = ctx.release_svc.create("later", "t", capture=taken.id)
    ctx.commit()
    assert made.content_hash == before.content_hash


def test_a_table_rebuilt_meanwhile_waits_for_the_capture(project, monkeypatch):
    root, ctx, url = project
    assert records_partitioning(ctx._session.get_bind()).partitions < 2
    original = LocalReleaseCaptureRepository.copy_collections
    done = threading.Event()
    engine = create_engine(url)

    def convert():
        convert_records_partitions(engine, 4)
        done.set()

    worker = threading.Thread(target=convert)

    def meanwhile(self, capture_id, dataset_ids):
        worker.start()
        # The conversion's swap needs the table to itself: it waits for the
        # capture's hold rather than leaving it an empty new table.
        assert not done.wait(2)
        return original(self, capture_id, dataset_ids)

    monkeypatch.setattr(LocalReleaseCaptureRepository, "copy_collections", meanwhile)
    try:
        taken = ctx.release_svc.capture()
    finally:
        worker.join(60)
        engine.dispose()
    assert done.is_set()
    assert taken.records == 50
    made = ctx.release_svc.create("v1", "t", capture=taken.id)
    ctx.commit()
    assert made.counts["records"] == 50


def test_the_snapshot_keeps_a_hosts_engine_view(project):
    # A host routes each transaction to its tenant with a `begin` hook on a
    # view of a shared engine (SET LOCAL search_path); the snapshot is a view
    # of that view and keeps the hook.
    from sqlalchemy import event

    from civex.context import _snapshot_engine

    _, ctx, url = project
    shared = create_engine(url)
    with shared.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS tenant_probe"))
    view = shared.execution_options(tenant="tenant_probe")

    @event.listens_for(view, "begin")
    def _route(conn):
        conn.exec_driver_sql("SET LOCAL search_path TO tenant_probe")

    try:
        with _snapshot_engine(view).begin() as conn:
            level = conn.execute(text("SHOW transaction_isolation")).scalar()
            schema = conn.execute(text("SELECT current_schema()")).scalar()
        assert (level, schema) == ("repeatable read", "tenant_probe")
        with shared.connect() as conn:
            assert (
                conn.execute(text("SHOW transaction_isolation")).scalar()
                == "read committed"
            )
    finally:
        shared.dispose()


def test_a_discard_waits_for_the_release_being_made(project, monkeypatch):
    from civex.domain.exceptions import NotFoundError
    from civex.services.release_capture import CapturedRecords

    root, ctx, _ = project
    taken = ctx.release_svc.capture()
    outcome: dict[str, object] = {}

    def discard():
        other = _open(root)
        try:
            other.release_svc.discard_capture(taken.id)
            other.commit()
            outcome["discarded"] = True
        except NotFoundError:
            outcome["gone"] = True
        finally:
            other.close()

    worker = threading.Thread(target=discard)
    real = CapturedRecords.pages

    def meanwhile(self):
        worker.start()
        worker.join(2)
        assert worker.is_alive()  # held by the release being made
        yield from real(self)

    monkeypatch.setattr(CapturedRecords, "pages", meanwhile)
    made = ctx.release_svc.create("v1", "t", capture=taken.id)
    ctx.commit()
    worker.join(30)
    assert made.counts["records"] == 50
    assert outcome == {"gone": True}


def test_the_capture_tables_are_ordinary_logged_tables(project):
    _, ctx, _ = project
    kinds = dict(
        ctx._session.execute(
            text(
                "SELECT relname, relpersistence FROM pg_class "
                "WHERE relname IN ('release_captures', 'release_capture_records', "
                "'release_capture_files')"
            )
        ).all()
    )
    assert kinds == dict.fromkeys(
        ["release_captures", "release_capture_records", "release_capture_files"], "p"
    )
