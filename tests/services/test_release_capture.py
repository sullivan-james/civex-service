"""A release taken when it is asked for (`ReleaseService.capture`) and made
later (`create(capture=...)`): the release is the data as it was when taken,
whatever changes in between."""

from __future__ import annotations

import io
import json
import random
import tracemalloc
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, insert, select

from civex.config import FileConfigStore, load_config_at
from civex.context import AppContext, build_context
from civex.db.models import (
    FileReference,
    Record,
    ReleaseCapture,
    ReleaseCaptureFile,
    ReleaseCaptureRecord,
)
from civex.domain import permissions as p
from civex.domain.ids import row_id
from civex.domain.exceptions import NotAllowedError, NotFoundError, ValidationError
from civex.domain.permissions import Permissions
from civex.domain.query import RecordQuery
from civex.project import Project
from civex.services.release_service import ReleaseScope


@pytest.fixture()
def study(ctx: AppContext):
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "name", "string")
    ctx.schema_svc.add_field("site", "photo", "file")
    ctx.schema_svc.create("sample", parent="site")
    ctx.schema_svc.add_field("sample", "depth", "float")
    ctx.collection_svc.create("north")
    ctx.collection_svc.create("south")
    photo = ctx.file_svc.store_bytes(b"a photo", "p.jpg")
    a = ctx.record_svc.add("north", "site", {"name": "A", "photo": photo.to_dict()})
    s1 = ctx.record_svc.add(
        "north", "sample", {"depth": 1.0}, parent_record_id=str(a.id)
    )
    ctx.record_svc.add("north", "sample", {"depth": 2.0}, parent_record_id=str(a.id))
    b = ctx.record_svc.add("south", "site", {"name": "B"})
    ctx.commit()
    return {"a": a, "b": b, "s1": s1, "photo": photo}


def _make(ctx: AppContext, name: str, **kw):
    made = ctx.release_svc.create(name, "Survey", **kw)
    ctx.commit()
    return made


def _records(ctx: AppContext, release) -> list[dict]:
    with ctx.release_svc.open_bundle(release.name) as (_, f):
        with zipfile.ZipFile(io.BytesIO(f.read())) as zf:
            lines = zf.read("records.jsonl").decode().splitlines()
    return [json.loads(line) for line in lines if line]


SCOPES = {
    "whole": lambda s: None,
    "collections": lambda s: ReleaseScope(collections=["north"]),
    "query": lambda s: ReleaseScope(query=RecordQuery(schema="sample")),
    "records": lambda s: ReleaseScope(records=[str(s["s1"].id)]),
    "records below": lambda s: ReleaseScope(records=[str(s["a"].id)], below=True),
}


@pytest.mark.parametrize("kind", list(SCOPES))
def test_made_from_a_capture_it_is_the_release_made_then(ctx, study, kind):
    scope = SCOPES[kind](study)
    taken = ctx.release_svc.capture(scope)
    now = _make(ctx, "now", scope=scope)
    later = _make(ctx, "later", capture=taken.id)
    assert later.content_hash == now.content_hash
    assert later.counts == now.counts
    assert later.scope == now.scope
    assert later.created_at == taken.created_at.replace(microsecond=0)
    assert sorted(r["id"] for r in _records(ctx, later)) == sorted(
        r["id"] for r in _records(ctx, now)
    )


def _edit(ctx: AppContext, rnd: random.Random, study) -> None:
    """One change of any kind a project sees: records added, edited, moved,
    deleted; a field added, renamed or removed; a collection added."""
    sites = ctx.record_svc.query_records(
        RecordQuery(schema="site", collection="north"), limit=1000
    )
    move = rnd.randrange(7)
    if move == 0:
        ctx.record_svc.add("north", "site", {"name": f"N{rnd.random()}"})
    elif move == 1 and sites:
        ctx.record_svc.update(str(rnd.choice(sites).id), {"name": "changed"})
    elif move == 2:
        ctx.record_svc.add(
            "north",
            "sample",
            {"depth": rnd.random()},
            parent_record_id=str(study["a"].id),
        )
    elif move == 3:
        ctx.record_svc.update(str(study["s1"].id), {"depth": rnd.random()})
    elif move == 4:
        name = f"extra{rnd.randrange(10**6)}"
        ctx.schema_svc.add_field("site", name, "string")
    elif move == 5 and len(sites) > 1:
        ctx.record_svc.delete(str(sites[-1].id))
    else:
        ctx.collection_svc.create(f"c{rnd.randrange(10**6)}")
    ctx.commit()


@pytest.mark.parametrize("seed", range(8))
def test_nothing_done_after_the_capture_changes_the_release(ctx, study, seed):
    rnd = random.Random(seed)
    scope = SCOPES[rnd.choice(list(SCOPES))](study)
    before = _make(ctx, "before", scope=scope)
    taken = ctx.release_svc.capture(scope)
    for _ in range(rnd.randrange(1, 12)):
        _edit(ctx, rnd, study)
    if rnd.random() < 0.5:
        ctx.record_svc.update(str(study["a"].id), {"name": "renamed"})
        ctx.schema_svc.update_field("site", "name", new_name="title")
        ctx.commit()
    after = _make(ctx, "after", capture=taken.id)
    assert after.content_hash == before.content_hash
    assert after.counts == before.counts


def test_equal_captures_make_equal_releases(ctx, study):
    first = ctx.release_svc.capture()
    second = ctx.release_svc.capture()
    one = _make(ctx, "one", capture=first.id)
    ctx.record_svc.add("south", "site", {"name": "late"})
    ctx.commit()
    two = _make(ctx, "two", capture=second.id)
    assert one.content_hash == two.content_hash


def test_a_capture_is_used_once(ctx, study):
    taken = ctx.release_svc.capture()
    _make(ctx, "v1", capture=taken.id)
    with pytest.raises(NotFoundError):
        _make(ctx, "v2", capture=taken.id)
    assert ctx._session.scalar(select(func.count()).select_from(ReleaseCapture)) == 0
    assert (
        ctx._session.scalar(select(func.count()).select_from(ReleaseCaptureRecord)) == 0
    )


def test_a_capture_whose_rows_are_gone_is_refused(ctx, study):
    # Rows lost from under a capture (removed by hand, a restore from before
    # it) are noticed by count.
    taken = ctx.release_svc.capture()
    ctx._session.execute(delete(ReleaseCaptureRecord))
    ctx.commit()
    with pytest.raises(ValidationError, match="no longer all there"):
        _make(ctx, "v1", capture=taken.id)
    assert ctx.release_svc.list_all() == []


def test_a_capture_takes_no_scope_and_no_code(ctx, study):
    taken = ctx.release_svc.capture()
    with pytest.raises(ValidationError, match="give no scope"):
        _make(ctx, "v1", capture=taken.id, scope=ReleaseScope())
    with pytest.raises(ValidationError, match="include code"):
        _make(ctx, "v1", capture=taken.id, include_workflows=True)
    with pytest.raises(NotFoundError):
        _make(ctx, "v1", capture="not-an-id")


def test_discarding_a_capture_frees_it(ctx, study):
    taken = ctx.release_svc.capture()
    ctx.release_svc.discard_capture(taken.id)
    ctx.commit()
    with pytest.raises(NotFoundError):
        ctx.release_svc.get_capture(taken.id)
    with pytest.raises(NotFoundError):
        ctx.release_svc.discard_capture(taken.id)
    old = ctx.release_svc.capture()
    assert ctx.release_svc.discard_captures(old.created_at) == 0
    later = datetime.now(timezone.utc) + timedelta(seconds=1)
    assert ctx.release_svc.discard_captures(later) == 1
    ctx.commit()
    assert ctx._session.scalar(select(func.count()).select_from(ReleaseCapture)) == 0


def test_the_name_captures_is_kept_for_the_routes(ctx, study):
    with pytest.raises(ValidationError):
        _make(ctx, "captures")


def test_chosen_records_come_once_each_and_parents_first(ctx, study):
    a, s1 = study["a"], study["s1"]
    ctx.schema_svc.create("core", parent="sample")
    child = ctx.record_svc.add("north", "core", {}, parent_record_id=str(s1.id))
    ctx.commit()
    # The child is chosen too and lies beneath the other chosen ones, also
    # by an id written in capitals: each record is copied once.
    ids = [str(child.id), str(s1.id).upper(), str(a.id), str(s1.id)]
    taken = ctx.release_svc.capture(ReleaseScope(records=ids, below=True))
    made = _make(ctx, "v1", capture=taken.id)
    lines = _records(ctx, made)
    order = [line["id"] for line in lines]
    assert len(order) == len(set(order)) == 4
    for line in lines:
        if line.get("parent"):
            assert order.index(line["parent"]) < order.index(line["id"])


def test_a_long_trail_is_followed_as_far_as_a_live_release(ctx):
    ctx.collection_svc.create("deep")
    ctx.schema_svc.create("k0")
    top = ctx.record_svc.add("deep", "k0", {})
    chain = [top]
    for k in range(1, 71):
        ctx.schema_svc.create(f"k{k}", parent=f"k{k - 1}")
        chain.append(
            ctx.record_svc.add("deep", f"k{k}", {}, parent_record_id=str(chain[-1].id))
        )
    ctx.commit()
    for scope in (
        ReleaseScope(records=[str(chain[-1].id)]),
        ReleaseScope(records=[str(top.id)], below=True),
    ):
        taken = ctx.release_svc.capture(scope)
        now = _make(ctx, f"now{len(ctx.release_svc.list_all())}", scope=scope)
        later = _make(ctx, f"later{len(ctx.release_svc.list_all())}", capture=taken.id)
        assert later.counts == now.counts
        assert later.content_hash == now.content_hash


def test_whoever_takes_or_makes_it_reads_every_collection(ctx, study, project_dir):
    north = ctx.collection_svc.get("north").id
    taken = ctx.release_svc.capture()
    ctx.commit()
    limited = build_context(
        Project(
            config=load_config_at(project_dir),
            config_store=FileConfigStore(project_dir),
            actor="someone",
            permissions=Permissions.of(p.READ, p.RELEASE, read_collections=[north]),
        )
    )
    try:
        with pytest.raises(NotAllowedError):
            limited.release_svc.capture()
        with pytest.raises(NotAllowedError):
            limited.release_svc.create("v1", "t", capture=taken.id)
    finally:
        limited.close()


def test_clean_up_keeps_a_file_the_capture_cites(ctx, study):
    photo = study["photo"]
    taken = ctx.release_svc.capture(ReleaseScope(collections=["north"]))
    assert ctx._session.scalars(select(ReleaseCaptureFile.sha256)).all() == [
        photo.sha256
    ]
    ctx.record_svc.update(str(study["a"].id), {"photo": None})
    ctx.commit()
    assert not ctx._session.scalar(
        select(func.count())
        .select_from(FileReference)
        .where(
            FileReference.sha256 == photo.sha256, FileReference.record_id.is_not(None)
        )
    )
    report = ctx.gc_svc.run(grace_days=0, dry_run=True)
    assert photo.sha256 not in {o.sha256 for o in report.deleted}
    made = _make(ctx, "v1", capture=taken.id)
    assert made.counts["files"] == 1
    report = ctx.gc_svc.run(grace_days=0, dry_run=True)
    assert photo.sha256 not in {o.sha256 for o in report.deleted}
    with ctx.release_svc.open_bundle("v1") as (_, f):
        assert f.read()


def test_taking_a_large_release_holds_no_records_in_memory(ctx):
    ctx.schema_svc.create("row")
    ctx.schema_svc.add_field("row", "text", "string")
    ctx.collection_svc.create("big")
    ctx.commit()
    field = ctx.schema_svc.resolver()(ctx.schema_svc.get("row").id).name_to_id["text"]
    dataset, schema = ctx.collection_svc.get("big").id, ctx.schema_svc.get("row").id
    now = datetime.now(timezone.utc)
    filler = "x" * 400
    for start in range(0, 20_000, 2_000):
        ctx._session.execute(
            insert(Record),
            [
                {
                    "id": row_id(),
                    "dataset_id": dataset,
                    "schema_id": schema,
                    "parent_record_id": None,
                    "data": {field: f"{filler}{k}"},
                    "created_at": now,
                    "updated_at": now,
                }
                for k in range(start, start + 2_000)
            ],
        )
    ctx.commit()
    tracemalloc.start()
    try:
        taken = ctx.release_svc.capture()
        _, taken_peak = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        made = _make(ctx, "big", capture=taken.id)
        _, made_peak = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        live = _make(ctx, "live")
        _, live_peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert taken.records == made.counts["records"] == 20_000
    assert made.content_hash == live.content_hash
    # 20,000 records of ~0.5 KB are ~10 MB: taking them copies them in the
    # database and holds none here.
    assert taken_peak < 4 * 1024 * 1024
    # Making the release reads them a page at a time: no more than making it
    # from the live records, whose cost is one line hash per record.
    assert made_peak < live_peak * 1.1 + 1024 * 1024


def test_on_a_project_that_serves_devices_it_holds_no_lock_while_it_copies(
    tmp_path,
):
    # Reading where the feed is numbers the edits waiting for a number: a
    # write, ended before the capture's own transaction begins (on SQLite the
    # capture would otherwise wait for it and fail as locked).
    from civex.context import build_local_context
    from civex.project import scaffold_project

    root = tmp_path / "served"
    scaffold_project(root)
    config = root / "_civex" / "config.toml"
    text = config.read_text()
    assert "[sync]" not in text
    config.write_text(text + "\n[sync]\nserve = true\n")
    served = build_local_context(load_config_at(root))
    try:
        served.schema_svc.create("site")
        served.collection_svc.create("north")
        served.record_svc.add("north", "site", {})
        served.commit()
        taken = served.release_svc.capture()
        assert taken.records == 1 and taken.feed_seq
        made = served.release_svc.create("v1", "t", capture=taken.id)
        served.commit()
        assert made.feed_seq == taken.feed_seq
    finally:
        served.close()


def test_a_capture_emptied_while_its_release_is_made_is_refused(
    ctx, study, monkeypatch
):
    from civex.services.release_capture import CapturedRecords

    taken = ctx.release_svc.capture()
    real = CapturedRecords.pages

    def cut_short(self):
        for page in real(self):
            yield page[:1]

    monkeypatch.setattr(CapturedRecords, "pages", cut_short)
    with pytest.raises(ValidationError, match="no longer all there"):
        _make(ctx, "v1", capture=taken.id)


def test_parents_come_first_across_a_record_not_chosen(ctx, study):
    a, s1 = study["a"], study["s1"]
    ctx.schema_svc.create("core", parent="sample")
    child = ctx.record_svc.add("north", "core", {}, parent_record_id=str(s1.id))
    ctx.commit()
    # A and its grandchild are chosen; the sample between them comes by
    # `below`.
    taken = ctx.release_svc.capture(
        ReleaseScope(records=[str(a.id), str(child.id)], below=True)
    )
    lines = _records(ctx, _make(ctx, "v1", capture=taken.id))
    order = [line["id"] for line in lines]
    assert len(order) == 4
    for line in lines:
        if line.get("parent"):
            assert order.index(line["parent"]) < order.index(line["id"])


def test_a_capture_with_the_scopes_defaults_spelled_out(releases_client, study):
    taken = releases_client.post("/api/releases/captures", json={}).json()
    made = releases_client.post(
        "/api/releases",
        json={
            "name": "v1",
            "title": "t",
            "capture": taken["id"],
            "include_workflows": False,
            "collections": None,
            "below": False,
        },
    )
    assert made.status_code == 201, made.text


def test_dated_when_taken_and_published_when_made(ctx, study):
    taken = ctx.release_svc.capture()
    asked = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=3)
    ctx._session.execute(ReleaseCapture.__table__.update().values(created_at=asked))
    ctx.commit()
    made = _make(ctx, "v1", capture=taken.id)
    assert made.created_at == asked
    assert made.published_at is not None
    assert made.published_at - asked >= timedelta(hours=3)
