"""A release laid out to leave the project: a BagIt bag (RFC 8493).

Every way a release's files come out as a folder or a zip makes the same
bag: the tag files at the top, everything else under `data/`, each stored
file once under `data/files/` at its path in the record hierarchy, and what
the release says about itself (`release.json`, `CITATION.cff`, ...) beside
them in `data/`:

    release-v1/
      bagit.txt, bag-info.txt
      manifest-sha256.txt        every payload file: data/files/... and data/*
      tagmanifest-sha256.txt     the three tag files above
      data/
        files/...                the files, a folder per record
        release.json, CITATION.cff, ...

The manifest is written a line at a time from the plan (a release's plan
may be on disk, `file_plan_spill`), so memory does not grow with the files.
Nothing here depends on today: the bag of a release is the same bag whenever
it is made (`Bagging-Date` is the release's own date).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from civex.domain import release_views
from civex.domain.crosswalk import bagit
from civex.domain.crosswalk import frictionless as fl
from civex.domain.file_refs import media_type_of
from civex.domain.release import CitationFacts, public_structure
from civex.domain.tables import TableSpec
from civex.domain.file_access import FilePlan
from civex.services.table_files import csv_dicts, csv_rows

#: Where the stored files go in a bag, and what `FileAccessService.export`
#: is given as its prefix.
FILES = bagit.PAYLOAD + "files/"
_CHUNK = 1 << 16  # read when hashing or copying: memory held, whatever the file


@dataclass(frozen=True)
class Generated:
    """A payload file made for the release (not a stored file): where it is
    in the bag, where it was written, its sha256 and size."""

    rel: str
    path: Path
    sha256: str
    size: int


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def generated(rel: str, path: Path) -> Generated:
    return Generated(rel, path, sha256_of(path), path.stat().st_size)


def file_rows(plan: FilePlan) -> Iterator[tuple[str, str, int]]:
    """(sha256, path, size) of each reachable file of the plan, by path: from
    its scratch file a page at a time for a whole plan, else from memory."""
    items: Any = plan.items
    if hasattr(items, "bag_rows"):
        yield from items.bag_rows()
        return
    yield from sorted(
        ((i.sha256, i.path, i.size) for i in items if i.available),
        key=lambda r: r[1],
    )


def files_digest(plan: FilePlan) -> str:
    """A hash of the files a plan reaches, each its sha256 and path (read a
    page at a time): what a release's views are made from beside its
    records, so a cached copy is never used for a different set of files."""
    h = hashlib.sha256()
    for sha, path, _ in file_rows(plan):
        h.update(f"{sha} {path}\n".encode("utf-8"))
    return h.hexdigest()


def write_manifest(
    path: Path,
    plan: FilePlan,
    prefix: str = "",
    extra: Iterable[Generated] = (),
) -> tuple[int, int]:
    """Write `path`: a sha256 manifest of the plan's reachable files (each
    path under `prefix`) and then `extra`. Returns (bytes, files) of what it
    names, for Payload-Oxum."""
    size = count = 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for sha, rel, n in file_rows(plan):
            f.write(bagit.manifest_line(sha, prefix + rel) + "\n")
            size += n
            count += 1
        for g in extra:
            f.write(bagit.manifest_line(g.sha256, g.rel) + "\n")
            size += g.size
            count += 1
    return size, count


#: Files an export puts at the top of its folder or zip (its marker, the note
#: of files that couldn't be reached): listed in the tag manifest when there.
EXPORT_TAGS = (".civex-export.json", "MISSING.txt")


def write_bag(
    dest: Path,
    plan: FilePlan,
    payload: list[Generated],
    info: bagit.BagInfo,
    record: Callable[[list[tuple[str, Path]]], None] | None = None,
) -> list[tuple[str, Path]]:
    """Make `dest` a bag: the stored files are (or will be, for a zip) under
    `data/files/` as the plan lays them out; `payload` are the files already
    written under `dest/data/`. Writes the manifest over both, `bag-info.txt`
    with the payload counted (`info`'s own counts are replaced), `bagit.txt`
    and the tag manifest. Returns (path in the bag, file) for every file
    written, the payload's included, to put beside the stored files in a
    zip. `record(written)` is told them all before the tag manifest is
    written (an export's marker records them), so the tag manifest lists the
    files an export put beside them as they end up (`EXPORT_TAGS`)."""
    manifest = dest / bagit.MANIFEST
    size, count = write_manifest(manifest, plan, FILES, payload)
    info = dataclasses.replace(info, payload_bytes=size, payload_files=count)
    out = [(g.rel, g.path) for g in payload]
    tags = [(bagit.MANIFEST, manifest)]
    for member, data in bagit.BAGIT.export("release", info).items():
        (dest / member).write_bytes(data)
        tags.append((member, dest / member))
    tagmanifest = dest / bagit.TAG_MANIFEST
    tagmanifest.touch()
    written = out + sorted(tags) + [(bagit.TAG_MANIFEST, tagmanifest)]
    if record is not None:
        record(written)
    listed = tags + [(m, dest / m) for m in EXPORT_TAGS if (dest / m).is_file()]
    with open(tagmanifest, "w", encoding="utf-8", newline="\n") as f:
        for member, file in sorted(listed):
            f.write(bagit.manifest_line(sha256_of(file), member) + "\n")
    return written


# -- the Data Package ------------------------------------------------------------

#: Where a release's tables go in a bag.
TABLES = bagit.PAYLOAD + fl.TABLES


def table_spec(structure: dict[str, Any]) -> TableSpec:
    """The one table spec a release's tables are written with (a Data
    Package's and a deposit's `data-<kind>.csv`): a table per kind, each row a
    record's id, its parent's and its fields (inherited ones too). When each
    record was made and changed is history, left out (and reading it for
    every row would hold memory per record)."""
    names = [
        f["name"]
        for s in structure.get("schemas") or []
        for f in s.get("fields") or []
        if isinstance(f, dict) and f.get("name")
    ]
    return TableSpec(
        columns=list(dict.fromkeys([*fl.META_COLUMNS, *names])), every_kind=True
    )


def write_tables(
    access: Any, selection: Any, plan: FilePlan, data: Path
) -> list[tuple[fl.Table, Generated]]:
    """Write the plan's tables (`table_spec`) into `data/tables/<kind>.csv`:
    each with its header as written, size and sha256."""
    folder = data / fl.TABLES
    folder.mkdir(parents=True, exist_ok=True)
    scratch = folder / ".writing"
    scratch.mkdir(exist_ok=True)
    try:
        made = access.write_tables(selection, plan, scratch)
        out = []
        for table, (_, written) in zip(plan.tables, made):
            name = f"{fl.resource_name(table.kind)}.csv"
            path = folder / name
            Path(written).replace(path)
            with open(path, encoding="utf-8", newline="") as f:
                header = next(csv_rows(f), [])
            g = generated(TABLES + name, path)
            out.append(
                (
                    fl.Table(table.kind, fl.TABLES + name, header, g.size, g.sha256),
                    g,
                )
            )
        return out
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def write_datapackage(
    facts: CitationFacts,
    structure: dict[str, Any],
    tables: list[fl.Table],
    plan: FilePlan,
    data: Path,
) -> Generated:
    """Write `data/datapackage.json`: the tables, and every stored file at its
    path under `data/files/` with its hash, size and media type, from the
    release's public structure (never what is kept back from a deposit)."""
    files = (
        fl.FileResource(fl.FILES + rel, sha, size, media_type_of(rel))
        for sha, rel, size in file_rows(plan)
    )
    design = fl.design_of(public_structure(structure))
    outside = _outside(tables, design, data)
    doc = fl.ReleasePackage(
        facts=facts,
        design=design,
        tables=[
            dataclasses.replace(t, outside=outside[t.schema])
            if t.schema in outside
            else t
            for t in tables
        ],
        files=files,
    )
    path = data / fl.DATAPACKAGE_JSON
    with open(path, "w", encoding="utf-8", newline="\n") as out:
        fl.write_package(doc, out)
    return generated(bagit.PAYLOAD + fl.DATAPACKAGE_JSON, path)


def _links(tables: list[fl.Table], design: dict[str, Any]) -> dict[str, dict[str, str]]:
    """The columns of each table that name a record of another table in the
    package (its parent's id, a single reference), with that table's kind:
    what a foreign key would be written for."""
    by_name = {s["name"]: s for s in design.get("schemas") or []}
    present = {t.schema for t in tables}
    out: dict[str, dict[str, str]] = {}
    for t in tables:
        schema = by_name.get(t.schema) or {}
        cols: dict[str, str] = {}
        parent = schema.get("parent")
        if parent in present and fl.PARENT in t.columns:
            cols[fl.PARENT] = parent
        for f in schema.get("fields") or []:
            target = (f.get("restrictions") or {}).get("schema")
            if f.get("type") == "reference" and target in present:
                if f["name"] in t.columns:
                    cols[f["name"]] = target
        if cols:
            out[t.schema] = cols
    return out


def _rows(path: Path) -> Iterator[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        yield from csv_dicts(f)


def _outside(
    tables: list[fl.Table], design: dict[str, Any], data: Path
) -> dict[str, frozenset[str]]:
    """The linking columns (`_links`) some of whose values name a record the
    release doesn't hold (a reference to a record outside its scope): a
    foreign key there would make the package invalid, so none is written.
    The ids are kept in a scratch SQLite file, not in memory."""
    links = _links(tables, design)
    if not links:
        return {}
    by_kind = {t.schema: t for t in tables}
    db_path = data / ".links.db"
    db = sqlite3.connect(db_path)
    try:
        db.execute("CREATE TABLE ids (kind TEXT, id TEXT, PRIMARY KEY (kind, id))")
        for kind in sorted({k for cols in links.values() for k in cols.values()}):
            db.executemany(
                "INSERT OR IGNORE INTO ids VALUES (?, ?)",
                (
                    (kind, row[fl.ID])
                    for row in _rows(data / by_kind[kind].path)
                    if row.get(fl.ID)
                ),
            )
        out: dict[str, frozenset[str]] = {}
        for schema, cols in links.items():
            bad: set[str] = set()
            for row in _rows(data / by_kind[schema].path):
                for col, kind in cols.items():
                    value = row.get(col)
                    if col in bad or not value:
                        continue
                    hit = db.execute(
                        "SELECT 1 FROM ids WHERE kind = ? AND id = ?", (kind, value)
                    ).fetchone()
                    if hit is None:
                        bad.add(col)
                if len(bad) == len(cols):
                    break
            if bad:
                out[schema] = frozenset(bad)
        return out
    finally:
        db.close()
        db_path.unlink(missing_ok=True)


# -- a release where no folders are kept (a deposit) -------------------------------

#: The bag's small documentation files a deposit also sends as they are, so
#: the repository previews them: copies of those in the bag (a few KB).
PREVIEWED = ("release.json", "CITATION.cff", "datacite.json", "datapackage.json")


def flatten(
    written: list[tuple[str, Path]], bag: bool
) -> tuple[list[tuple[str, Path]], list[tuple[str, Path]], str]:
    """How a release folder (`write_bag`'s files, its stored files apart)
    travels to a repository that keeps no folders, so that each file goes
    once and unzipping every zip into the folder the rest were downloaded to
    gives the release as its download does: (files sent as they are, by
    name; members of the zips, by path; the path the stored files go under
    in the zips). A bag keeps its tag files outside and its whole payload
    (`data/`) in the zips, and its small documentation files (`PREVIEWED`)
    also go as they are, copies a repository can preview; without one, the
    files at the top of `data/` go as they are and its folders (`tables/`)
    in the zips, beside `files/`."""
    loose: list[tuple[str, Path]] = []
    zipped: list[tuple[str, Path]] = []
    for rel, path in written:
        inner = rel if bag else rel.removeprefix(bagit.PAYLOAD)
        (zipped if "/" in inner else loose).append((inner, path))
        if bag and rel.removeprefix(bagit.PAYLOAD) in PREVIEWED:
            loose.append((rel.removeprefix(bagit.PAYLOAD), path))
    return loose, zipped, (FILES if bag else fl.FILES)


# -- the views, generated and cached ----------------------------------------------

COPY_NAME = release_views.COPY_NAME
_INDEX = "index.json"


@dataclass
class Views:
    """A release's views as generated: each file with its path in the bag
    (`data/...`) and where it is in the cache, and for `release.json` an
    entry per view (its standard, version and hash) so a download can be
    checked."""

    files: list[Generated]
    entries: list[dict[str, Any]]
    #: What stopped a ticked view (e.g. DataCite without a publisher).
    skipped: dict[str, list[str]]

    def of(self, rel_prefix: str) -> list[Generated]:
        return [g for g in self.files if g.rel.startswith(rel_prefix)]


#: How long a reader's lease keeps a cached copy from being removed (one
#: left by a process that died stops counting then).
LEASE_SECONDS = 3600
#: How many bytes of views a host keeps cached, all releases together, when
#: it says nothing (`generate`'s `budget`): the least recently used go first.
DEFAULT_BUDGET = 5 * 1024**3
_CACHE = "civex-release-views"


def _cache_base(scratch: Path | None) -> Path:
    return (Path(scratch) if scratch else Path(tempfile.gettempdir())) / _CACHE


def _cache_root(scratch: Path | None, release_id: str) -> Path:
    return _cache_base(scratch) / release_id


@contextmanager
def _locked(root: Path) -> Iterator[None]:
    """Hold the release's cache lock (a file lock, so other processes wait
    too) while copies are looked up, leased, put in place or removed."""
    root.mkdir(parents=True, exist_ok=True)
    with open(root / ".lock", "a+b") as f:
        if sys.platform == "win32":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


def forget(scratch: Path | None, release_id: str) -> None:
    """Remove a release's cached views (it was yanked or discarded, or its
    project is going: `ReleaseService.purge_views`), leases and half-made
    copies too, under its lock. The lock file stays: another process may be
    waiting on it, and one made afresh would not be the one it waits on."""
    root = _cache_root(scratch, release_id)
    if not root.is_dir():
        return
    with _locked(root):
        for child in root.iterdir():
            if child.name == ".lock":
                continue
            if child.is_dir():
                _remove(root, child.name)
            else:
                child.unlink(missing_ok=True)


def _load(folder: Path, key: str) -> Views | None:
    try:
        index = json.loads((folder / _INDEX).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if index.get("key") != key:
        return None
    files = [
        Generated(rel, folder / rel, sha, size) for rel, sha, size in index["files"]
    ]
    if not all(g.path.is_file() for g in files):
        return None
    return Views(files, index["entries"], index["skipped"])


def _leased(root: Path, name: str) -> bool:
    """Whether an export is reading the copy `name` (a lease younger than
    `LEASE_SECONDS`)."""
    now = time.time()
    for lease in root.glob(f"{name}.lease-*"):
        try:
            if now - lease.stat().st_mtime < LEASE_SECONDS:
                return True
            lease.unlink(missing_ok=True)
        except OSError:
            continue
    return False


def _remove(root: Path, name: str) -> None:
    """Take a copy away (the caller holds the lock and checked no lease)."""
    trash = root / f".gone-{uuid.uuid4().hex}"
    try:
        (root / name).rename(trash)  # gone at once; then removed
    except OSError:
        return
    shutil.rmtree(trash, ignore_errors=True)


#: What an export makes or removes on the way (`_make`, `_remove`).
_LEFT = (".making-", ".gone-")


def _tidy(root: Path, keep: str) -> None:
    """Remove the release's other copies (made from an older citation, DOI,
    set of files or views) that no export is reading: at most one copy per
    release once they are done, and what a crashed export left (a copy half
    made whose lease ran out, a removal cut short). Under the lock."""
    for other in root.iterdir():
        if other.name == keep or not other.is_dir():
            continue
        if other.name.startswith(".") and not other.name.startswith(_LEFT):
            continue
        if not _leased(root, other.name):
            _remove(root, other.name)


def _bytes(folder: Path) -> int:
    total = 0
    for dirpath, _, names in os.walk(folder):
        for n in names:
            try:
                total += os.stat(os.path.join(dirpath, n)).st_size
            except OSError:
                pass
    return total


def _copies(base: Path) -> list[tuple[float, int, Path, str]]:
    """Every cached copy of every release: (last used, bytes, release root,
    copy name). A copy being made (`.making-*`, leased while it is) counts
    as used never, so one a crashed export left behind goes first (as does
    a removal cut short, `.gone-*`)."""
    out = []
    for root in base.iterdir() if base.is_dir() else []:
        if not root.is_dir():
            continue
        for copy in root.iterdir():
            if copy.name.startswith(_LEFT) and copy.is_dir():
                out.append((0.0, _bytes(copy), root, copy.name))
                continue
            if not copy.is_dir() or copy.name.startswith("."):
                continue
            try:
                index = copy / _INDEX
                used = index.stat().st_mtime
                size = int(json.loads(index.read_text("utf-8")).get("bytes") or 0)
            except (OSError, ValueError):
                continue
            out.append((used, size, root, copy.name))
    return out


def _evict(base: Path, budget: int) -> None:
    """Remove the least recently used copies, of any release, that no export
    is reading, until what is cached fits `budget` bytes."""
    copies = sorted(_copies(base))
    total = sum(size for _, size, _, _ in copies)
    for _, size, root, name in copies:
        if total <= budget:
            return
        with _locked(root):
            if _leased(root, name):
                continue
            _remove(root, name)
        total -= size


def purge(scratch: Path | None, release_ids: Iterable[str]) -> None:
    """Remove every cached view of these releases (a host calls it, through
    `ReleaseService.purge_views`, before a project is deleted)."""
    for release_id in release_ids:
        forget(scratch, release_id)


@contextmanager
def generate(
    *,
    key: str,
    release_id: str,
    scratch: Path | None,
    views: list[str],
    make: Callable[
        [Path, list[str]], tuple[dict[str, list[Generated]], dict[str, list[str]]]
    ],
    budget: int = DEFAULT_BUDGET,
) -> Iterator[Views]:
    """The release's `views`, from the cache when it holds them under `key`,
    else made by `make(folder, views)` (which writes each view's files under
    `folder/data/` and returns them by view, and what stopped any) into a
    fresh folder that is then renamed into place: never a half-made copy
    handed out. The copy is leased while the caller reads it (inside the
    `with`); the lease is taken under the release's lock, as copies are
    removed, so tidying away the release's other copies (and evicting the
    least recently used of every release past `budget` bytes) never removes
    one an export is reading. A copy under the same key made by another
    export at the same time is used, not replaced."""
    root = _cache_root(scratch, release_id)
    name = key[:32]
    lease = root / f"{name}.lease-{uuid.uuid4().hex}"
    with _locked(root):
        lease.touch()
        found = _load(root / name, key)
    try:
        if found is None:
            found = _make(root, name, key, views, make)
        with _locked(root):
            _tidy(root, name)
        try:
            os.utime(root / name / _INDEX)  # used now: last to be evicted
        except OSError:
            pass
        _evict(root.parent, budget)
        yield found
    finally:
        lease.unlink(missing_ok=True)


def _renew(lease: Path, done: threading.Event) -> None:
    """Keep a copy's lease fresh while it is made, however long that takes:
    only one whose maker died runs out."""
    while not done.wait(LEASE_SECONDS / 4):
        try:
            os.utime(lease)
        except OSError:
            return


def _make(
    root: Path,
    name: str,
    key: str,
    views: list[str],
    make: Callable[
        [Path, list[str]], tuple[dict[str, list[Generated]], dict[str, list[str]]]
    ],
) -> Views:
    with _locked(root):  # leased before anything that tidies can see it
        fresh = Path(tempfile.mkdtemp(prefix=".making-", dir=root))
        lease = root / f"{fresh.name}.lease-{uuid.uuid4().hex}"
        lease.touch()
    done = threading.Event()
    renew = threading.Thread(target=_renew, args=(lease, done), daemon=True)
    renew.start()
    try:
        made, skipped = make(fresh, views)
        entries = []
        files: list[Generated] = []
        for v in release_views.VIEWS:
            if v.key not in made:
                continue
            own = made[v.key]
            files += own
            entry: dict[str, Any] = {
                "view": v.key,
                "name": v.label,
                "version": v.version,
            }
            if own:
                entry["sha256"] = release_views.view_hash(
                    [(g.rel, g.sha256) for g in own]
                )
            entries.append(entry)
        index = {
            "key": key,
            "files": [(g.rel, g.sha256, g.size) for g in files],
            "bytes": sum(g.size for g in files),
            "entries": entries,
            "skipped": skipped,
        }
        (fresh / _INDEX).write_text(json.dumps(index), "utf-8")
        target = root / name
        with _locked(root):
            if not target.exists():
                os.rename(fresh, target)
            got = _load(target, key)
            if got is None and fresh.exists():
                # A broken copy (cut short, or a file taken away): replaced.
                _remove(root, name)
                os.rename(fresh, target)
                got = _load(target, key)
        if got is not None:
            return got
        raise OSError("The release's views could not be kept in the scratch folder")
    finally:
        done.set()
        renew.join()
        lease.unlink(missing_ok=True)
        if fresh.exists():
            shutil.rmtree(fresh, ignore_errors=True)


def place(views: Views, dest: Path) -> list[Generated]:
    """Copy the generated views into the bag at `dest` (copies, never links:
    a file changed in an export must not change the cached one); the files as
    placed."""
    out = []
    for g in views.files:
        target = dest / g.rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(g.path, target)
        out.append(dataclasses.replace(g, path=target))
    return out
