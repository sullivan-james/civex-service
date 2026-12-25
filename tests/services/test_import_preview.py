"""The preview of an import: the collection as it would be, in a copy; and what
is changed there done by the import too."""

from __future__ import annotations

from dataclasses import replace

import pytest

from civex.context import build_context
from civex.domain import file_import as fi
from civex.services import file_import_runs as runs, import_preview

from tests.services.test_file_import_folders import NEW, _of, _run, _spec, sea

__all__ = ["sea"]


@pytest.fixture()
def shown(ctx, sea):
    spec = _spec(links=NEW)
    preview = import_preview.build(ctx, spec, str(sea))
    inner = build_context(preview.project)
    yield spec, preview, inner
    inner.close()
    import_preview.drop(preview.owner)


def test_a_preview_changes_nothing_and_says_what_is_missing(ctx, sea, shown):
    _, preview, inner = shown
    got = import_preview.state(preview)
    assert got.new == {"species": 1, "encounter": 3, "recording": 4}
    assert [(m.kind, m.field, m.records) for m in got.missing] == [
        ("encounter", "place", 3)
    ]
    assert (got.edits, got.skip) == ({}, [])
    assert {r.data["name"] for r in _of(inner, "encounter")} == {
        "s125",
        "s167",
        "South s88",
    }
    ctx.rollback()
    assert _of(ctx, "encounter") == [] and len(_of(ctx, "species")) == 1


def test_what_is_changed_in_it_the_import_does_too(ctx, sea, shown):
    spec, preview, inner = shown
    svc = inner.record_svc
    by_name = {r.data["name"]: r for r in _of(inner, "encounter")}
    tursiops = next(r for r in _of(inner, "species") if r.data["latin"] == "tursiops")
    for r in by_name.values():
        svc.update(str(r.id), {**r.data, "place": "Oahu"})
    south = str(by_name["South s88"].id)
    svc.update(south, {**svc.get(south).data, "name": "S88"})
    s125 = str(by_name["s125"].id)
    # A record the import itself makes: another id in the project.
    svc.update(s125, {**svc.get(s125).data, "species": str(tursiops.id)})
    lone = next(
        r
        for r in _of(inner, "recording")
        if str(r.parent_record_id) == str(by_name["s167"].id)
    )
    svc.delete(str(lone.id))
    inner.commit()

    got = import_preview.state(preview)
    assert got.missing == [] and got.kept == 0
    assert got.skip == ["Steno/North/s167/2002-09-02 08-14-22/wav files/c.wav"]
    final = replace(spec, edits=got.edits, skip=got.skip)
    ctx.rollback()
    done = _run(ctx, final, sea)
    assert (done.status, done.not_set) == (runs.DONE, [])
    real = {r.data["name"]: r.data for r in _of(ctx, "encounter")}
    assert {n: d["place"] for n, d in real.items()} == {"s125": "Oahu", "S88": "Oahu"}
    made = next(r for r in _of(ctx, "species") if r.data["latin"] == "tursiops")
    assert str(real["s125"]["species"]) == str(made.id)
    assert len(_of(ctx, "recording")) == 3


def test_changes_stay_when_the_preview_is_made_again(ctx, sea, shown):
    spec, preview, inner = shown
    r = _of(inner, "encounter")[0]
    inner.record_svc.update(str(r.id), {**r.data, "place": "Oahu"})
    inner.commit()
    edits = import_preview.state(preview).edits
    ctx.rollback()
    again = import_preview.build(ctx, replace(spec, edits=edits), str(sea))
    got = import_preview.state(again)
    assert got.edits == edits
    assert [m.records for m in got.missing] == [2]


def test_a_record_that_was_there_is_changed_where_it_is(ctx, sea):
    steno = _of(ctx, "species")[0]
    preview = import_preview.build(ctx, _spec(links=NEW), str(sea))
    inner = build_context(preview.project)
    inner.record_svc.update(str(steno.id), {"latin": "Steno bredanensis"})
    inner.commit()
    inner.close()
    got = import_preview.state(preview)
    assert got.edits == {fi.THERE + str(steno.id): {"latin": "Steno bredanensis"}}


def test_changes_are_not_saved_with_the_import(ctx, sea):
    svc = ctx.file_import_svc
    key = svc.save(_spec(links=NEW, edits={"file:a": {"x": 1}}, skip=["b"]))
    saved = svc.get_saved(key)
    assert (saved.edits, saved.skip) == ({}, [])
