"""Audit reproduction (BUG 2, civex-model-audit §6.2): a local (web) edit on
the authority reads the record without a lock, then writes its WHOLE data
back. A device push that commits on the authority between that read and that
write is overwritten on the authority's row, while the history entry the web
edit logs is computed against the stale read, so it does not mention the
pushed field. Devices replay push-then-edit and keep the pushed value: the
copies diverge silently.

The interleaving is deterministic: the push is run from a hook placed just
before the record repository's write (no threads, no timing). The authority
is two contexts on one SQLite project: `authority` serves the push (as the
server's sync route would), `web` makes the local edit (as a web request on
another connection would).

Marked xfail(strict) while it reproduces: it flips to a failure once fixed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import uuid

from sqlalchemy import select

from civex.config import load_config_at
from civex.db.models import AuditLog
from civex.context import build_local_context
from civex.testing.convergence import differences
from civex.testing.peers import snapshots


@pytest.fixture()
def web(tmp_path: Path, authority) -> Iterator:
    """A second context on the authority's own project: the web app's."""
    ctx = build_local_context(load_config_at(tmp_path / "authority"))
    yield ctx
    ctx.close()


def _hook_before_write(monkeypatch, ctx, before: Callable[[], None]) -> None:
    """Run `before` once, between `RecordService.update`'s read of the record
    and the repository's write of its data."""
    repo = ctx.record_svc._records  # noqa: SLF001 - test seam
    real = repo.update
    fired: list[bool] = []

    def update(id, data):
        if not fired:
            fired.append(True)
            before()
        return real(id, data)

    monkeypatch.setattr(repo, "update", update)


def _race(monkeypatch, pair, web, edit: Callable[[str], None]):
    laptop, phone, record = pair
    rid = str(record.id)
    laptop.sync_svc.sync()
    phone.sync_svc.sync()

    # The laptop changes depth; its push reaches the authority while the
    # web edit of site is between its read and its write.
    laptop.record_svc.update(rid, {"site": "x", "depth": 99.0})
    laptop.commit()
    _hook_before_write(monkeypatch, web, laptop.sync_svc.sync)
    edit(rid)
    web.commit()
    return laptop, phone, rid


def _settle(authority, laptop, phone) -> None:
    for _ in range(2):
        laptop.sync_svc.sync()
        phone.sync_svc.sync()


def _value(ctx, rid: str) -> dict:
    return {
        k: v for k, v in ctx.record_svc.get(rid).data.items() if k in ("site", "depth")
    }


def record_uuid(rid: str) -> uuid.UUID:
    return uuid.UUID(rid)


def _web_patch(web):
    return lambda rid: web.record_svc.patch(rid, {"site": "web"})


def test_the_push_reached_the_authority_before_the_web_write(
    monkeypatch, pair, authority, web
):
    """Pins what happens (passes today): the push was accepted and numbered
    before the web write, and the web's history entry, computed against its
    read, names only the field it edited, and the authority holds no
    conflict about the record."""
    laptop, phone, rid = _race(monkeypatch, pair, web, _web_patch(web))
    # The laptop's edit was accepted and numbered on the authority.
    assert laptop.sync_repo.meta().cursor == authority.sync_repo.head_seq()
    authority._session.expire_all()  # noqa: SLF001 - see the web's commit
    rows = (
        authority._session.execute(  # noqa: SLF001 - test inspection only
            select(AuditLog)
            .where(
                AuditLog.entity_type == "record", AuditLog.entity_id == record_uuid(rid)
            )
            .order_by(AuditLog.local_seq)
        )
        .scalars()
        .all()
    )
    pushed, web_entry = rows[-2], rows[-1]
    assert pushed.device == "laptop" and pushed.hub_seq is not None
    assert [v for k, v in pushed.delta.items() if k.startswith("data.")] == [
        {"before": 1.0, "after": 99.0}
    ]
    assert [v for k, v in web_entry.delta.items() if k.startswith("data.")] == [
        {"before": "x", "after": "web"}
    ]
    assert authority.sync_repo.list_conflicts() == []


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="BUG 2: an unlocked local read-modify-write on the authority "
    "overwrites a push that lands between its read and its write; devices "
    "keep the pushed value, the authority does not",
)
def test_a_push_during_a_web_patch_is_not_lost(monkeypatch, pair, authority, web):
    laptop, phone, rid = _race(monkeypatch, pair, web, _web_patch(web))
    _settle(authority, laptop, phone)
    # The web changed site, the laptop changed depth: both should survive.
    assert _value(authority, rid) == {"site": "web", "depth": 99.0}


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="BUG 2: after the lost update, devices and authority disagree and "
    "nothing reports it",
)
def test_devices_and_authority_agree_after_a_web_patch_race(
    monkeypatch, pair, authority, web
):
    laptop, phone, rid = _race(monkeypatch, pair, web, _web_patch(web))
    _settle(authority, laptop, phone)
    expected = snapshots(authority)
    diff = differences(expected, snapshots(laptop)) + differences(
        expected, snapshots(phone)
    )
    assert diff == []


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="BUG 2: the same lost update through PATCH /api/records/{id} "
    "(merge, with a base for the field it edits)",
)
def test_a_push_during_an_http_patch_is_not_lost(
    monkeypatch, tmp_path, pair, authority
):
    from fastapi.testclient import TestClient

    from civex.repositories.local.record_repo import (
        LocalRecordRepository as RecordRepository,
    )
    from civex.server.app import create_app

    laptop, phone, record = pair
    rid = str(record.id)
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    laptop.record_svc.update(rid, {"site": "x", "depth": 99.0})
    laptop.commit()

    # Every request builds its own context, so the seam is the class.
    real = RecordRepository.update
    fired: list[bool] = []

    def update(self, id, data):
        if not fired:
            fired.append(True)
            laptop.sync_svc.sync()
        return real(self, id, data)

    monkeypatch.setattr(RecordRepository, "update", update)
    monkeypatch.chdir(tmp_path / "authority")
    client = TestClient(create_app(), raise_server_exceptions=False)
    res = client.patch(
        f"/api/records/{rid}",
        json={"data": {"site": "web"}, "merge": True, "base": {"site": "x"}},
    )
    assert res.status_code == 200, res.text
    assert fired
    monkeypatch.setattr(RecordRepository, "update", real)
    authority._session.expire_all()  # noqa: SLF001 - see the web's commit
    _settle(authority, laptop, phone)
    assert _value(authority, rid) == {"site": "web", "depth": 99.0}
