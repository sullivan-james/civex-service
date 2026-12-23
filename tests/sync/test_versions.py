"""What an authority keeps of each thing's latest change (`_versions.py`)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import delete, select, update

import civex
from civex.db.models import EntityDeparture, EntityVersion, SyncMeta
from civex.repositories.local import _versions
from civex.testing.versions import versions_wrong


def _tables(ctx) -> tuple[list, list]:
    ctx.sync_repo.versions()
    ctx.commit()
    v, d = EntityVersion, EntityDeparture
    return (
        sorted(map(tuple, ctx._session.execute(select(*v.__table__.c))), key=str),
        sorted(map(tuple, ctx._session.execute(select(*d.__table__.c))), key=str),
    )


def _busy(laptop) -> tuple[str, str]:
    """A record moved out of `study`, and one deleted for good."""
    laptop.collection_svc.create("extra")
    moved, gone = (
        str(laptop.record_svc.add("study", "encounter", {"site": s}).id) for s in "ab"
    )
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.record_svc.move("extra", ids=[moved])
    laptop.record_svc.delete(gone)
    laptop.record_svc.purge(gone)
    laptop.commit()
    laptop.sync_svc.sync()
    return moved, gone


@pytest.mark.parametrize("chunk", [1, 3, 20_000])
def test_read_in_any_pieces_it_says_the_same(pair, authority, monkeypatch, chunk):
    """At once, as a project from before the tables is, or as it goes."""
    laptop, _, _ = pair
    monkeypatch.setattr(_versions, "FOLD_CHUNK", chunk)
    moved, gone = _busy(laptop)
    study = authority.collection_svc.get("study").id
    first = _tables(authority)
    assert versions_wrong(authority) == []
    row = authority._session.get(EntityVersion, uuid.UUID(gone))
    assert row.gone and row.was_in == study
    left = authority._session.scalars(select(EntityDeparture)).all()
    assert [(str(d.record_id), d.dataset_id) for d in left] == [(moved, study)]
    # (the purge erased what the first look at the record saw, so not `first_seq`)
    for table in (EntityVersion, EntityDeparture):
        authority._session.execute(delete(table))
    authority._session.execute(update(SyncMeta).values(versions_to=None))
    authority.commit()
    again = _tables(authority)
    assert [r[:2] + r[3:] for r in again[0]] == [r[:2] + r[3:] for r in first[0]]
    assert again[1] == first[1]


def test_it_outlives_the_history(pair, authority):
    laptop, _, _ = pair
    _busy(laptop)
    authority.commit()
    later = datetime.now(timezone.utc) + timedelta(days=4000)
    authority.audit_svc.prune(later, True)
    authority.commit()
    assert authority.sync_repo.feed_floor() > 0
    assert versions_wrong(authority) == []
    versions, left = _tables(authority)
    assert sum(1 for v in versions if v[4]) == 1 and len(left) == 1
    assert authority.sync_repo.versions() == 0  # (it saw everything)


def test_thinning_loses_nothing_not_read_yet(pair, authority):
    """A move made on the authority itself, which no device has asked about
    (so it has no number) when its values go."""
    from civex.testing.convergence import thin

    study = authority.collection_svc.get("study").id
    authority.collection_svc.create("extra")
    record = authority.record_svc.add("study", "encounter", {"site": "a"})
    authority.commit()
    authority.record_svc.move("extra", ids=[str(record.id)])
    authority.commit()
    thin(authority)
    _tables(authority)
    left = authority._session.scalars(select(EntityDeparture)).all()
    assert [(d.record_id, d.dataset_id) for d in left] == [(record.id, study)]


def test_a_device_keeps_none(pair):
    laptop, _, _ = pair
    _busy(laptop)
    assert _tables(laptop) == ([], [])


def test_nothing_erases_history_before_it_is_read():
    """Every function that deletes history entries reads them first (`fold`)."""
    root = Path(civex.__file__).parent
    erases = re.compile(
        r"delete\(\s*AuditLog\b|_s\.delete\(entry\)|DELETE FROM audit_log\b"
        r"|query\(AuditLog\)[^\n]*\.delete\("
    )
    found = 0
    for path in root.rglob("*.py"):
        if "migrations" in path.parts:
            continue
        for body in re.split(r"\n(?=    def |def )", path.read_text(encoding="utf-8")):
            if hit := erases.search(body):
                found += 1
                read = body.find("_versions.fold(")
                assert 0 <= read < hit.start(), (path.name, body[:80])
    assert found >= 3
