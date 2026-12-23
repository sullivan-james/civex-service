"""`changes`: what changed after a number, each thing once and as it is now
(`services/sync_changes.py`)."""

from __future__ import annotations

import random
import uuid

import pytest

from civex.domain.exceptions import CivexError, ValidationError
from civex.domain.sync import ENTITY_ORDER, RESET_FLOOR
from civex.testing.convergence import act_roughly, limited_to, populate, thin
from civex.testing.peers import snapshots

from .test_scoped_devices import SECRET, Study


def _held(ctx) -> dict[tuple[str, str], dict]:
    return {(k, s["id"]): s for k, all_ in snapshots(ctx).items() for s in all_}


def _read(ctx, after: int, limit: int = 500, collection=None) -> list:
    """Every item, `limit` at a time, each page a request of its own."""
    items, start = [], None
    while True:
        page = ctx.authority_svc.changes(after, start, limit, collection)
        ctx.commit()
        assert page.reset is None
        # (a record come into sight brings all its notes at once)
        assert len(page.items) <= limit or {i.kind for i in page.items} == {"note"}
        items += page.items
        if page.next is None:
            return items
        assert page.next != start
        start = page.next


def _taken(held: dict, items: list) -> dict:
    """What a copy that held `held` holds once it has taken these."""
    out = dict(held)
    for item in items:
        if item.state is not None:
            out[item.kind, item.id] = item.state
            continue
        out.pop((item.kind, item.id), None)
        if item.kind != "record":
            continue
        for key, s in list(out.items()):
            if key[0] == "note" and s["record_id"] == item.id:
                del out[key]  # (a record takes its notes)
            elif key[0] == "record" and s["parent_record_id"] == item.id:
                out[key] = {**s, "parent_record_id": None}
    return out


def _note(ctx, rng: random.Random, step: int) -> None:
    rows = [r for r in snapshots(ctx)["record"] if not r["deleted_at"]]
    if rows:
        ctx.note_svc.add(rng.choice(rows)["id"], f"note {step}")
        ctx.commit()


@pytest.mark.parametrize("seed", range(12))
def test_whatever_was_held_the_changes_since_make_it_what_is_there(project, seed):
    """For someone who reads everything, and for someone who reads one
    collection that records move in and out of."""
    authority, rng = project("authority"), random.Random(f"changes-{seed}")
    populate(authority)
    limited = limited_to(authority, authority.collection_svc.get("study").id)
    readers = (authority, limited)
    moments, seen = [], set(_held(limited))
    for step in range(45):
        if step % 4 == 0:
            head = authority.authority_svc.head()
            authority.commit()
            moments.append((head, [_held(c) for c in readers]))
        try:
            _note(authority, rng, step) if rng.random() < 0.3 else act_roughly(
                authority, rng, step
            )
        except CivexError:
            authority._session.rollback()
        seen |= _held(limited).keys()
        if step == 25:
            thin(authority)
    for ctx in readers:
        ctx._session.expire_all()
    now = [_held(c) for c in readers]
    for after, then in moments:
        for ctx, before, there in zip(readers, then, now, strict=True):
            items = _read(ctx, after, rng.choice([1, 3, 500]))
            assert _taken(before, items) == there, f"after {after}"
            if ctx is limited:
                assert {(i.kind, i.id) for i in items} <= seen
    for ctx, there in zip(readers, now, strict=True):
        items = _read(ctx, 0, 7)
        assert _taken({}, items) == there
        assert all(i.state is not None for i in items) and len(items) == len(there)


def test_a_newly_readable_collection_comes_whole(project, authority):
    """Its own things, whenever they changed, and a record that has left it."""
    study = Study(project, authority)
    left = str(study.vault_records[0].id)
    after = authority.authority_svc.head()
    authority.record_svc.update(left, {"site": "fine to read"})
    authority.record_svc.move("open", ids=[left])
    authority.commit()
    assert _read(study.only_open, after, collection=study.vault.id) == []
    study.widen(study.open.id, study.vault.id)
    items = _read(study.only_open, after, 1, study.vault.id)
    assert [i.kind for i in items] == ["dataset", "record", "record", "record", "note"]
    assert {i.id for i in items if i.kind == "record"} == {
        str(r.id) for r in study.vault_records
    }


def test_nothing_of_a_hidden_collection_is_told(project, authority):
    study = Study(project, authority)
    after = authority.authority_svc.head()
    edited, purged, out = (str(r.id) for r in study.vault_records)
    authority.record_svc.update(edited, {"site": f"{SECRET} again"})
    authority.record_svc.delete(purged)
    authority.record_svc.purge(purged)
    hidden = authority.collection_svc.create(f"{SECRET} place")
    authority.record_svc.move(hidden.name, ids=[out])
    gone = str(study.open_records[1].id)
    authority.record_svc.move("vault", ids=[gone])
    authority.commit()
    items = _read(study.only_open, after)
    assert [(i.kind, i.id, i.state) for i in items] == [("record", gone, None)]
    assert SECRET not in str(_read(study.only_open, 0))


def test_from_before_what_is_known_it_says_to_read_everything(pair, authority):
    """A project whose history was forgotten before it kept each thing's
    latest change can't say what went before that."""
    from civex.db.models import SyncMeta

    authority.sync_repo.versions()
    authority._session.get(SyncMeta, 1).versions_from = 5
    authority.commit()
    page = authority.authority_svc.changes(4, None, 100)
    assert page.reset == RESET_FLOOR and not page.items
    assert authority.authority_svc.changes(5, None, 100).reset is None
    assert authority.authority_svc.changes(0, None, 100).items


@pytest.mark.parametrize("start", ["x", "99~", "0~nonsense", "1~5:no-id", "-1~"])
def test_a_cursor_that_is_none_is_refused(pair, authority, start):
    with pytest.raises(ValidationError, match="Not a page cursor"):
        authority.authority_svc.changes(1, start, 10)


def test_a_page_is_cut_by_size_too(pair, authority, monkeypatch):
    from civex.services import sync_authority

    monkeypatch.setattr(sync_authority, "SNAPSHOT_PAGE_BYTES", 1)
    whole = _read(authority, 0)
    page = authority.authority_svc.changes(0, None, 500)
    assert len(page.items) == 1 and page.next and len(whole) > 3
    assert [i.kind for i in whole] == sorted(
        (i.kind for i in whole), key=ENTITY_ORDER.index
    )
    assert all(uuid.UUID(i.id) and i.seq for i in whole)
