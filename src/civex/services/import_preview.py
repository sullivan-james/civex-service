"""The collection as an import would leave it, to look through and change.

A preview is the project's own database copied, with the import run on the
copy: the same code and rules, no file opened or copied. The server serves it
as a project of its own (`server/previews`), so the person sees it on the
collection's ordinary page. Values changed and records deleted there are read
back (`changes`) as `spec.edits` and `spec.skip`, which the import then does.

Fields are not required in the copy, so what is missing shows as empty and can
be filled in, many at once; `missing` counts it. One preview a project, in
`_civex/.cache/previews`, gone when another is made or the server stops.
Only for a project whose database is SQLite.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy.engine import make_url

from civex.config import FileConfigStore, SyncConfig
from civex.domain import features, file_import as fi
from civex.domain.chunks import chunks
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.permissions import DELETE, READ, WRITE_RECORDS, Permissions
from civex.services import file_import_edits
from civex.services.file_import_runs import FAILED, LEFT, STOPPED, RunInfo

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.project import Project

#: Files a preview brings in; of a larger folder it shows the first of them.
FILES = 5000
#: What may be done in one: what the import can do too.
MAY = Permissions.of(READ, WRITE_RECORDS, DELETE)
#: What the preview's server does: records and their pages, no settings.
FEATURES = frozenset({features.VOLUMES})


@dataclass
class Preview:
    id: str
    owner: str  # the project it is of: its folder
    root: Path
    project: Project
    spec: fi.FileImportSpec
    run: RunInfo
    collection_id: str
    #: (kind, field, field id) of what a new record must have.
    required: list[tuple[str, str, str]]
    names: dict[str, str] = field(default_factory=dict)  # record -> `edits` name
    #: Files not brought in, by why.
    left: dict[str, int] = field(default_factory=dict)

    @property
    def db(self) -> Path:
        return self.root / "_civex" / "civex.db"

    @property
    def base(self) -> Path:
        """The database as the import left it, before the person's changes."""
        return self.root / "_civex" / "base.db"


@dataclass
class Missing:
    kind: str
    field: str
    records: int


@dataclass
class State:
    """A preview as it is now."""

    new: dict[str, int]  # by kind
    there: dict[str, int]  # records that were there, given something
    missing: list[Missing]
    edits: dict[str, dict[str, Any]]
    skip: list[str]
    kept: int = 0  # deleted here, but there before: the import leaves them


_previews: dict[str, Preview] = {}
_lock = threading.Lock()


_building = threading.Lock()
_latest: dict[str, str] = {}  # owner -> the one last asked for


def get(preview_id: str, owner: str | None = None) -> Preview:
    found = _previews.get(preview_id)
    if found is None or owner is not None and found.owner != owner:
        raise NotFoundError("That preview isn't here any more. Go back and look again.")
    return found


def drop(owner: str, home: Path | None = None) -> None:
    """Forget a project's preview, and any a stopped server left in `home`."""
    from civex.context import _get_engine

    with _lock:
        gone = [p for p in _previews.values() if p.owner == owner]
        for p in gone:
            del _previews[p.id]
    for p in gone:
        _get_engine(p.project.config.db.url).dispose()
        shutil.rmtree(p.root, ignore_errors=True)
    if home is not None:
        shutil.rmtree(home, ignore_errors=True)


def _copy(source: Path, target: Path) -> None:
    with _open(source) as a, sqlite3.connect(target) as b:
        a.backup(b)
    a.close()
    b.close()


def _open(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _database(ctx: AppContext) -> Path:
    url = make_url(ctx.config.db.url)
    if url.get_backend_name() != "sqlite" or not url.database:
        raise ValidationError("A preview needs a project kept in SQLite.")
    return Path(url.database)


def build(
    ctx: AppContext,
    spec: fi.FileImportSpec,
    folder: str,
    stop: Callable[[], bool] | None = None,
    progress: Callable[[RunInfo], None] | None = None,
) -> Preview:
    """The project as `spec` run on `folder` would leave it. One is made at a
    time: asking for another stops the one being made."""
    owner, mine = str(ctx.config.project_root), uuid.uuid4().hex[:12]
    asked = stop or (lambda: False)
    _latest[owner] = mine

    def over() -> bool:  # stopped, or another was asked for since
        return asked() or _latest.get(owner) != mine

    with _building:
        if over():
            raise ValidationError("Stopped.")
        with ctx.file_import_svc.runs.read_before() as earlier:
            return _build(ctx, spec, folder, mine, earlier, over, progress)


def _build(
    ctx: AppContext,
    spec: fi.FileImportSpec,
    folder: str,
    preview_id: str,
    earlier: Callable[[str, int, float], str | None],
    stop: Callable[[], bool],
    progress: Callable[[RunInfo], None] | None,
) -> Preview:
    from civex.context import build_context

    source, config = _database(ctx), ctx.config
    owner = str(config.project_root)
    home = config.civex_dir / ".cache" / "previews"
    drop(owner, home)
    root = home / preview_id
    (root / "_civex").mkdir(parents=True)
    db = root / "_civex" / "civex.db"
    url = f"sqlite:///{db.as_posix()}"
    (root / "_civex" / "config.toml").write_text(f'[db]\nurl = "{url}"\n')
    _copy(source, db)
    required = _no_longer_required(db)
    store = config.store_config
    project = replace(
        ctx.project,
        config=replace(
            config,
            project_root=root,
            db=replace(config.db, url=url),
            store=replace(
                store,
                volumes={
                    n: replace(
                        v,
                        path=str(config.project_root / Path(v.path).expanduser()),
                    )
                    for n, v in store.volumes.items()
                },
            ),
            sync=SyncConfig(),
        ),
        config_store=FileConfigStore(root),
        engine=None,
        read_engine=None,
        live=None,
        features=FEATURES | {features.SERVER_PATH_IMPORT},
    )
    inner = build_context(project)
    try:
        svc = inner.file_import_svc
        svc.earlier = earlier
        svc.pretends, svc.outside = True, ctx.file_import_svc._own_folders()
        run = svc.start(
            replace(spec, keep=fi.COPY, name=spec.name.strip() or "Preview"),
            folder,
            confirm_bytes=2**62,
            limit=FILES,
        )
        run = svc.run(run.id, stop, progress)
        if run.status in ("failed", STOPPED):
            raise ValidationError(run.error or "Stopped.")
        names: dict[str, str] = {}
        with svc.runs.rows(run.id) as rows:
            for name, rid in file_import_edits.names_of(svc, spec, rows):
                names.setdefault(rid, name)
            left = {
                r.reason or r.state: 0 for r in rows.page([LEFT, FAILED], limit=1000)
            }
            for r in rows.page([LEFT, FAILED], limit=1000):
                left[r.reason or r.state] += 1
        for rid in _there(source, names):
            names[rid] = fi.THERE + rid
        collection = str(inner.collection_svc.get(spec.collection).id)
    except BaseException:
        inner.close()
        drop(owner, home)
        raise
    inner.close()
    made = Preview(
        preview_id,
        owner,
        root,
        replace(project, features=FEATURES, permissions=MAY),
        spec,
        run,
        collection,
        required,
        names,
        left,
    )
    _copy(db, made.base)
    with _lock:
        _previews[preview_id] = made
    return made


def _no_longer_required(db: Path) -> list[tuple[str, str, str]]:
    con = sqlite3.connect(db)
    with con:
        out = [
            (kind, name, str(uuid.UUID(fid)))
            for kind, name, fid in con.execute(
                "SELECT s.name, f.name, f.id FROM fields f "
                "JOIN schemas s ON s.id = f.schema_id WHERE f.required "
                "AND f.deleted_at IS NULL AND s.deleted_at IS NULL "
                "AND (f.default_value IS NULL OR f.default_value = 'null')"
            )
        ]
        con.execute("UPDATE fields SET required = 0")
    con.close()
    return out


def _there(source: Path, ids: Iterable[str]) -> list[str]:
    """Which of these records the project already has."""
    con = _open(source)
    out: list[tuple[str]] = []
    for part in chunks([uuid.UUID(i).hex for i in ids], 500):
        marks = ",".join("?" * len(part))
        out += con.execute(f"SELECT id FROM records WHERE id IN ({marks})", part)
    con.close()
    return [str(uuid.UUID(i)) for (i,) in out]


def state(preview: Preview) -> State:
    """What the preview holds now, and what the person changed in it."""
    con = _open(preview.db)
    con.execute("ATTACH DATABASE ? AS was", (f"{preview.base.as_uri()}?mode=ro",))
    try:
        return _state(preview, con)
    finally:
        con.close()


def _state(preview: Preview, con: sqlite3.Connection) -> State:
    fields = {
        str(uuid.UUID(i)): (name, dtype)
        for i, name, dtype in con.execute("SELECT id, name, dtype FROM fields")
    }
    edits = {n: dict(v) for n, v in preview.spec.edits.items()}
    gone: set[str] = set()
    kept = 0
    for raw_id, now, was, deleted in con.execute(
        "SELECT w.id, r.data, w.data, r.id IS NULL OR r.deleted_at IS NOT NULL "
        "FROM was.records w LEFT JOIN records r ON r.id = w.id "
        "WHERE w.deleted_at IS NULL AND "
        "(r.id IS NULL OR r.deleted_at IS NOT NULL OR r.data IS NOT w.data)"
    ):
        rid = str(uuid.UUID(raw_id))
        name = preview.names.get(rid, fi.THERE + rid)
        if deleted:
            if name.startswith(fi.THERE):
                kept += 1
            else:
                gone.add(rid)
                edits.pop(name, None)
            continue
        new, old = json.loads(now), json.loads(was)
        for key in {*new, *old}:
            field_name, dtype = fields.get(key, ("", "file"))
            if new.get(key) == old.get(key) or dtype in ("file", "file_list"):
                continue
            edits.setdefault(name, {})[field_name] = _portable(new.get(key), preview)
    skip = set(preview.spec.skip)
    if gone:
        runs = preview.root / "_civex" / "imports" / "runs"
        from civex.services.file_import_runs import RunStore

        with RunStore(runs).rows(preview.run.id) as rows:
            for page in file_import_edits.saved_rows(rows):
                skip.update(r.path for r in page if r.record_id in gone)

    new_ids = {i for i, n in preview.names.items() if not n.startswith(fi.THERE)}
    counts: dict[str, dict[str, int]] = {"new": {}, "there": {}}
    empty: dict[tuple[str, str], int] = {}
    needs: dict[str, list[tuple[str, str]]] = {}
    for kind, name, fid in preview.required:
        needs.setdefault(kind, []).append((name, fid))
    for part in chunks([uuid.UUID(i).hex for i in preview.names], 500):
        marks = ",".join("?" * len(part))
        for raw_id, kind, data in con.execute(
            "SELECT r.id, s.name, r.data FROM records r "
            f"JOIN schemas s ON s.id = r.schema_id WHERE r.id IN ({marks}) "
            "AND r.deleted_at IS NULL",
            part,
        ):
            is_new = str(uuid.UUID(raw_id)) in new_ids
            by = counts["new" if is_new else "there"]
            by[kind] = by.get(kind, 0) + 1
            if is_new and kind in needs:
                values = json.loads(data)
                for name, fid in needs[kind]:
                    if values.get(fid) in (None, "", []):
                        empty[(kind, name)] = empty.get((kind, name), 0) + 1
    return State(
        counts["new"],
        counts["there"],
        [Missing(k, f, n) for (k, f), n in empty.items()],
        edits,
        sorted(skip),
        kept,
    )


def _portable(value: Any, preview: Preview) -> Any:
    """A value with the records the import makes named as `edits` names them."""
    if isinstance(value, list):
        return [_portable(v, preview) for v in value]
    name = preview.names.get(value) if isinstance(value, str) else None
    return {"made": name} if name and not name.startswith(fi.THERE) else value
