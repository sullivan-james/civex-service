"""A local (web) edit on the authority against a push landing meanwhile
(civex-model-audit §6.2, "BUG 2").

It used to read the record without a lock and write its whole data back, so
a push that committed between that read and the save was overwritten on the
authority's row, while the history entry, computed against the stale read,
did not mention the pushed field: devices kept the pushed value and the
copies diverged silently. Every local edit now reads what it writes back
through `lock_for_edit` (the record repository refuses a data write
otherwise), so a push lands either before that read, and is in it, or after
the save.

Interleavings are deterministic, with no threads or timing: the push runs
from a hook just after the edit's first, unlocked lookup of the record (where
the old code read what it saved), and a second connection checks that
nothing can write the record between the locked read and the save. The
authority is two contexts on one SQLite project: `authority` serves the push
(as the sync route would), `web` makes the local edit (as a web request on
another connection would).
"""

from __future__ import annotations

import ast
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import civex
from civex.config import load_config_at
from civex.context import build_local_context
from civex.domain.dtos import RecordChangesDTO
from civex.domain.exceptions import ConflictMovedError
from civex.repositories.local.record_repo import LocalRecordRepository
from civex.testing import build_study
from civex.testing.convergence import differences
from civex.testing.peers import snapshots


@pytest.fixture()
def web(tmp_path: Path, authority) -> Iterator:
    """A second context on the authority's own project: the web app's."""
    ctx = build_local_context(load_config_at(tmp_path / "authority"))
    yield ctx
    ctx.close()


def _after_first_lookup(monkeypatch, target, push: Callable[[], None]) -> None:
    """Run `push` once, right after the edit's first lookup of the record
    (`get_by_prefix`): on a repository, or on the class for the contexts a
    server builds per request."""
    real = target.get_by_prefix
    fired: list[bool] = []

    def after(found):
        if not fired:
            fired.append(True)
            push()
        return found

    if isinstance(target, type):
        monkeypatch.setattr(
            target, "get_by_prefix", lambda self, *a, **k: after(real(self, *a, **k))
        )
    else:
        monkeypatch.setattr(
            target, "get_by_prefix", lambda *a, **k: after(real(*a, **k))
        )


def _repo(ctx) -> LocalRecordRepository:
    return ctx.record_svc._records  # noqa: SLF001 - test seam


def _start(pair, change: dict) -> tuple:
    """Both devices up to date; then the laptop changes the record, not yet
    sent."""
    laptop, phone, record = pair
    rid = str(record.id)
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    laptop.record_svc.update(rid, change)
    laptop.commit()
    return laptop, phone, rid


def _settle(laptop, phone) -> None:
    for _ in range(2):
        laptop.sync_svc.sync()
        phone.sync_svc.sync()


def _value(ctx, rid: str) -> dict:
    ctx._session.expire_all()  # noqa: SLF001 - see the other context's commit
    data = ctx.record_svc.get(rid).data
    return {k: v for k, v in data.items() if k in ("site", "depth")}


def _disagree(authority, *devices) -> list[str]:
    expected = snapshots(authority)
    return [d for ctx in devices for d in differences(expected, snapshots(ctx))]


def test_a_push_during_a_web_patch_is_kept(monkeypatch, pair, authority, web):
    laptop, phone, rid = _start(pair, {"site": "x", "depth": 99.0})
    _after_first_lookup(monkeypatch, _repo(web), laptop.sync_svc.sync)
    web.record_svc.patch(rid, {"site": "web"})
    web.commit()
    _settle(laptop, phone)

    assert _value(authority, rid) == {"site": "web", "depth": 99.0}
    assert _disagree(authority, laptop, phone) == []
    assert laptop.sync_repo.list_conflicts() == []
    assert phone.sync_repo.list_conflicts() == []


def test_a_push_during_an_http_patch_is_kept(monkeypatch, tmp_path, pair, authority):
    from fastapi.testclient import TestClient

    from civex.server.app import create_app

    laptop, phone, rid = _start(pair, {"site": "x", "depth": 99.0})
    _after_first_lookup(monkeypatch, LocalRecordRepository, laptop.sync_svc.sync)
    monkeypatch.chdir(tmp_path / "authority")
    client = TestClient(create_app(), raise_server_exceptions=False)
    res = client.patch(
        f"/api/records/{rid}",
        json={"data": {"site": "web"}, "merge": True, "base": {"site": "x"}},
    )
    assert res.status_code == 200, res.text
    monkeypatch.undo()
    _settle(laptop, phone)

    assert _value(authority, rid) == {"site": "web", "depth": 99.0}
    assert _disagree(authority, laptop, phone) == []


def test_a_web_patch_of_the_field_a_push_changed_is_refused(
    monkeypatch, pair, authority, web
):
    """Both changed `site`: the web edit, made from what it showed ("x"), is
    refused with the value there now, as any edit begun from an old value
    is; the push stays, and every copy agrees."""
    laptop, phone, rid = _start(pair, {"site": "laptop", "depth": 1.0})
    _after_first_lookup(monkeypatch, _repo(web), laptop.sync_svc.sync)
    with pytest.raises(ConflictMovedError) as refused:
        web.record_svc.patch(rid, {"site": "web"}, base={"site": "x"})
    web.rollback()
    assert refused.value.current == {"site": "laptop"}
    _settle(laptop, phone)
    assert _value(authority, rid) == {"site": "laptop", "depth": 1.0}
    assert _disagree(authority, laptop, phone) == []


def _foreign_write_refused(db: Path, rid: str) -> bool:
    """Whether another connection, not waiting, is kept from writing the
    record right now."""
    other = sqlite3.connect(db, timeout=0)
    try:
        other.execute(
            "UPDATE records SET updated_at = updated_at WHERE id = ?",
            (uuid.UUID(rid).hex,),
        )
        other.commit()
        return False
    except sqlite3.OperationalError as e:
        return "locked" in str(e)
    finally:
        other.close()


@pytest.mark.parametrize("how", ["patch", "update", "bulk edit"])
def test_nothing_writes_the_record_between_an_edits_read_and_its_save(
    monkeypatch, tmp_path, pair, web, how
):
    _, _, record = pair
    rid = str(record.id)
    repo = _repo(web)
    seen: list[bool] = []
    for name in ("update", "update_many"):
        real = getattr(repo, name)

        def checked(*args, _real=real, **kwargs):
            seen.append(_foreign_write_refused(tmp_path / "authority/civex.db", rid))
            return _real(*args, **kwargs)

        monkeypatch.setattr(repo, name, checked)
    edits: dict[str, Callable[[], object]] = {
        "patch": lambda: web.record_svc.patch(rid, {"site": "web"}),
        "update": lambda: web.record_svc.update(rid, {"site": "web", "depth": 1.0}),
        "bulk edit": lambda: web.record_svc.apply_changes(
            RecordChangesDTO(update={uuid.UUID(rid): {"site": "web"}})
        ),
    }
    edits[how]()
    web.commit()
    assert seen and all(seen)
    assert _value(web, rid)["site"] == "web"


def test_a_records_data_is_written_only_once_locked(authority):
    record = build_study(authority)
    repo = _repo(authority)
    with pytest.raises(RuntimeError, match="lock_for_edit"):
        repo.update(record.id, {})
    authority.rollback()
    [held] = repo.lock_for_edit([record.id])
    repo.update(held.id, held.data)
    authority.commit()
    with pytest.raises(RuntimeError, match="lock_for_edit"):
        repo.update_many([(record.id, {})], record.updated_at)  # a new transaction
    authority.rollback()


# -- the one way in ---------------------------------------------------------

_SRC = Path(civex.__file__).parent
# Every function that writes a record's `data` column. The record
# repository's two check the lock (below); the sync applier writes what a
# push or the feed says, under the feed's lock (`lock_feed` and the records
# `FOR UPDATE`, `push_scope`).
_DATA_WRITERS = {
    ("repositories/local/record_repo.py", "update"),
    ("repositories/local/record_repo.py", "update_many"),
}
_APPLIERS = {"repositories/local/sync_repo.py"}


def _sets_data(fn: ast.FunctionDef) -> bool:
    """`row.data = ...`, or an `update(Record)` whose values carry `data`."""
    updates_records = False
    carries_data = False
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Attribute) and t.attr == "data" for t in node.targets
        ):
            name = getattr(node.targets[0], "value", None)
            if isinstance(name, ast.Name) and name.id != "self":
                return True
        if isinstance(node, ast.Call):
            if getattr(node.func, "id", None) == "update" and any(
                getattr(a, "id", None) == "Record" for a in node.args
            ):
                updates_records = True
            if getattr(node.func, "attr", None) == "values" and any(
                k.arg == "data" for k in node.keywords
            ):
                carries_data = True
        if isinstance(node, ast.Dict) and any(
            isinstance(k, ast.Constant) and k.value == "data" for k in node.keys
        ):
            carries_data = True
    return updates_records and carries_data


def test_every_write_of_a_records_data_checks_the_lock():
    """No module writes a record's data except the record repository's
    `update` and `update_many` (and the sync applier), and both refuse a
    record that `lock_for_edit` did not read in this transaction: so every
    local read-modify-write of a record goes through that one lock."""
    found: set[tuple[str, str]] = set()
    for path in sorted(_SRC.rglob("*.py")):
        rel = path.relative_to(_SRC).as_posix()
        if rel.startswith("db/migrations/") or rel in _APPLIERS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and _sets_data(fn):
                found.add((rel, fn.name))
    assert found == _DATA_WRITERS
    repo = ast.parse(
        (_SRC / "repositories/local/record_repo.py").read_text(encoding="utf-8")
    )
    [cls] = [
        n
        for n in repo.body
        if isinstance(n, ast.ClassDef) and n.name == "LocalRecordRepository"
    ]
    for fn in cls.body:
        if isinstance(fn, ast.FunctionDef) and fn.name in {"update", "update_many"}:
            assert "self._require_held(" in ast.unparse(fn), fn.name
