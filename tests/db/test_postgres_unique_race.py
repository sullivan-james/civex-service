"""Two saves at once on PostgreSQL can't both take the same unique value. Runs
only when CIVEX_TEST_POSTGRES_URL is set."""

from __future__ import annotations

import os
import threading
import uuid

import pytest
from sqlalchemy import create_engine, text

from civex.config import load_config
from civex.context import build_local_context
from civex.domain.exceptions import DuplicateRecordError
from civex.domain.query import RecordQuery
from civex.project import scaffold_project

_SERVER = os.environ.get("CIVEX_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not _SERVER, reason="CIVEX_TEST_POSTGRES_URL not set")


def test_the_second_of_two_saves_at_once_is_refused(tmp_path, monkeypatch) -> None:
    assert _SERVER
    name = f"civex_{uuid.uuid4().hex[:12]}"
    admin = create_engine(_SERVER, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    root = tmp_path / "p"
    scaffold_project(root, db_url=_SERVER.rsplit("/", 1)[0] + f"/{name}")
    monkeypatch.chdir(root)
    one, two = (build_local_context(load_config()) for _ in range(2))
    try:
        one.schema_svc.create("sample")
        one.schema_svc.add_field("sample", "code", "string")
        one.schema_svc.set_unique_keys("sample", [["code"]])
        one.collection_svc.create("north")
        one.commit()
        one.record_svc.add("north", "sample", {"code": "S-101"})  # not committed yet
        met: list[Exception] = []

        def second() -> None:
            try:
                two.record_svc.add("north", "sample", {"code": "S-101"})
                two.commit()
            except Exception as e:  # noqa: BLE001 -- looked at below
                met.append(e)
                two.rollback()

        thread = threading.Thread(target=second)
        thread.start()
        thread.join(1)
        assert thread.is_alive()  # it waits for the first to finish
        one.commit()
        thread.join(20)
        assert [type(e) for e in met] == [DuplicateRecordError]
        assert len(one.record_svc.query_records(RecordQuery(collection="north"))) == 1
    finally:
        for ctx in (one, two):
            ctx.close()
            ctx._session.get_bind().dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()
