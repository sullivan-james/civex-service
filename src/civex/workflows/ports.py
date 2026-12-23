"""A step's ports on disk: the one path rule, reading and writing each kind,
their hashes, and the store that keeps their files by hash.

A step gets its inputs under `in/` and leaves what it gives under `out/`,
each port at a fixed path (`port_path`):

- Table: `<name>.csv` with `<name>.types.csv` beside it (columns `name`,
  `dtype`; dtypes are civex's: integer, float, boolean, date, datetime,
  string, file). An empty cell is no value (Table Schema `missingValues
  [""]`), so an empty string and no value are the same. `.types.csv` is the
  source of the table's schema; `datapackage.json` is generated from it.
- Files: a folder `<name>/`, any depth.
- Value: `<name>.txt`, one value. Written with one trailing newline; read
  with one trailing newline (`\\n` or `\\r\\n`) dropped, so `echo` and
  `printf` both give the same value.

A port's hash: a Value's is its text's (as written, with the newline); a
Table's covers its csv and types together; a Folder's is that of a sorted
listing of (path, sha256) for every file in it (empty folders count for
nothing). The same content under any name hashes the same.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import shutil
import tempfile
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from itertools import batched, islice
from pathlib import Path
from typing import Any, Protocol

from civex.domain.exceptions import CivexError
from civex.domain.crosswalk.frictionless import (
    DATAPACKAGE_JSON,
    FileResource,
    Port,
    port_package,
)
from civex.domain.table_import import infer_dtype
from civex.services.release_package import sha256_of
from civex.services.table_files import csv_rows
from civex.services.table_files import write_table as _write_csv
from civex.workflows.step_files import is_safe_output

KINDS = ("table", "files", "value")
DTYPES = ("integer", "float", "boolean", "date", "datetime", "string", "file")
TYPES_SUFFIX = ".types.csv"
TYPES_COLUMNS = ["name", "dtype"]
#: What a step may leave in `out/` beside its gives, read by the executor.
RESERVED = ("failed.csv", "warnings.txt", DATAPACKAGE_JSON)
#: Rows a missing `.types.csv` is guessed from.
GUESS_ROWS = 1000
MAX_VALUE_BYTES = 64 * 1024
#: Characters of a value the run's page shows.
VALUE_SHOWN = 2000


class PortError(CivexError, ValueError):
    """A port that isn't there or isn't what it says, in plain words."""

    kind = "port_error"


class Slot(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def required(self) -> bool: ...


# -- the path rule ---------------------------------------------------------------


def port_path(side: Path, name: str, kind: str) -> Path:
    """Where port `name` of `kind` is under `side` (a step's `in/` or `out/`)."""
    if kind == "table":
        return side / f"{name}.csv"
    if kind == "files":
        return side / name
    if kind == "value":
        return side / f"{name}.txt"
    raise PortError(f"A port is a table, files or a value, not {kind!r}.")


def types_path(csv_path: Path) -> Path:
    return csv_path.with_name(csv_path.name[: -len(".csv")] + TYPES_SUFFIX)


# -- tables ----------------------------------------------------------------------


def write_table(
    path: Path, dtypes: dict[str, str], rows: Iterable[dict[str, Any]]
) -> int:
    """`path` and its `.types.csv` from `dtypes` (column -> dtype, in column
    order) and rows (dicts by column), with the release tables' cell rule.
    Returns how many rows were written."""
    for column, dtype in dtypes.items():
        if dtype not in DTYPES:
            raise PortError(f"Column {column!r}: {dtype!r} is not a port dtype.")
    write_types(path, dtypes)
    batches = (list(b) for b in batched(rows, 500))
    return _write_csv(path, "csv", list(dtypes), batches, newline="\n")


def write_types(path: Path, dtypes: dict[str, str]) -> None:
    types = [{"name": c, "dtype": d} for c, d in dtypes.items()]
    _write_csv(types_path(path), "csv", TYPES_COLUMNS, [types], newline="\n")


def read_types(path: Path) -> dict[str, str]:
    """A table's columns and dtypes, from its `.types.csv`, checked against
    the csv's own header."""
    with types_path(path).open(encoding="utf-8", newline="") as f:
        reader = csv_rows(f)
        if next(reader, None) != TYPES_COLUMNS:
            raise PortError(f"{types_path(path).name} starts with: name,dtype")
        dtypes = {row[0]: row[1] for row in reader if row}
    for column, dtype in dtypes.items():
        if dtype not in DTYPES:
            raise PortError(f"{types_path(path).name}: {dtype!r} is not a dtype.")
    if list(dtypes) != _header(path):
        raise PortError(f"{types_path(path).name} names other columns than {path.name}")
    return dtypes


def _header(path: Path) -> list[str]:
    with path.open(encoding="utf-8", newline="") as f:
        return next(csv_rows(f), [])


def _guess_types(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8", newline="") as f:
        rows = csv_rows(f)
        columns = next(rows, [])
        head = list(islice(filter(None, rows), GUESS_ROWS))
    out = {}
    for i, c in enumerate(columns):
        dtype = infer_dtype([row[i] if i < len(row) else None for row in head])
        out[c] = dtype if dtype in DTYPES else "string"
    write_types(path, out)
    return out


# -- values ----------------------------------------------------------------------


def write_value(path: Path, value: str) -> None:
    path.write_bytes((value + "\n").encode("utf-8"))


def read_value(path: Path) -> str:
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise PortError(f"{path.name} is not UTF-8 text") from None
    for end in ("\r\n", "\n"):
        if text.endswith(end):
            return text[: -len(end)]
    return text


# -- hashes ----------------------------------------------------------------------


def _listing_hash(pairs: Iterable[tuple[str, str]]) -> str:
    listing = json.dumps(sorted(pairs), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(listing.encode("utf-8")).hexdigest()


def _resource(path: Path, rel: str) -> FileResource:
    if path.is_symlink():
        raise PortError(f"{rel} is a link; a step gives files, not links")
    media = mimetypes.guess_type(path.name)[0] or ""
    return FileResource(rel, sha256_of(path), path.stat().st_size, media)


def _value_port(name: str, value: str) -> Port:
    """A Value as it is kept: its text and one newline, however it was written."""
    data = (value + "\n").encode("utf-8")
    sha = hashlib.sha256(data).hexdigest()
    f = FileResource(f"{name}.txt", sha, len(data), "text/plain")
    return Port(name, "value", sha, (f,))


def read_port(side: Path, name: str, kind: str) -> Port:
    """Port `name` as it is under `side`, with its hash and the files it is
    made of (paths relative to `side`)."""
    path = port_path(side, name, kind)
    rel = path.relative_to(side).as_posix()
    if kind == "value":
        return _value_port(name, read_value(path))
    if kind == "table":
        dtypes = read_types(path)
        table = _resource(path, rel)
        types = _resource(
            types_path(path), types_path(path).relative_to(side).as_posix()
        )
        sha = _listing_hash([("csv", table.sha256), ("types", types.sha256)])
        return Port(name, kind, sha, (table,), tuple(dtypes.items()), types)
    if path.is_symlink() or not path.is_dir():
        raise PortError(f"{rel} is not a folder")
    files = tuple(
        _resource(p, p.relative_to(side).as_posix())
        for p in sorted(path.rglob("*"))
        if p.is_symlink() or p.is_file()
    )
    return files_port(name, files)


def manifest(ports: Iterable[Port]) -> bytes:
    """The text of `datapackage.json`, generated from the ports beside it."""
    return json.dumps(port_package(ports), indent=1, ensure_ascii=False).encode("utf-8")


# -- reading what a step gave ----------------------------------------------------


@dataclass
class Outputs:
    ports: dict[str, Port] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def read_outputs(
    gives: Iterable[Slot], out_dir: Path, store: PortStore | None = None
) -> Outputs:
    """The declared gives a step left in `out_dir` (kept in `store` when
    given). A missing required give is an error; a file the step didn't
    declare is a warning, never a product."""
    if out_dir.is_symlink() or not out_dir.is_dir():
        raise PortError("The step removed its out/ folder")
    out = Outputs()
    claimed = set(RESERVED)
    for slot in gives:
        path = port_path(out_dir, slot.name, slot.kind)
        claimed.add(path.name)
        if slot.kind == "table":
            claimed.add(types_path(path).name)
        if not (path.exists() or path.is_symlink()):
            if slot.required:
                raise PortError(f"The step gave no {slot.name}: write out/{path.name}")
            continue
        _check_plain(out_dir, path, slot.kind)
        if slot.kind == "table" and not types_path(path).exists():
            _guess_types(path)
            out.warnings.append(
                f"out/{types_path(path).name} is missing: column types were "
                f"guessed from the first {GUESS_ROWS:,} rows"
            )
        port = read_port(out_dir, slot.name, slot.kind)
        if store is not None:
            store.put(out_dir, port)
        out.ports[slot.name] = port
    for entry in sorted(p.name for p in out_dir.iterdir()):
        if entry not in claimed:
            out.warnings.append(f"out/{entry} is not one of the step's gives: left out")
    return out


def _check_plain(out_dir: Path, path: Path, kind: str) -> None:
    """Only a plain file is read: a link or a device could be anything on
    this machine. (A folder's files are checked as each is read.)"""
    if kind == "files":
        return
    beside = [types_path(path)] if kind == "table" else []
    for p in (path, *(b for b in beside if b.is_symlink() or b.exists())):
        if not is_safe_output(out_dir, p.name):
            raise PortError(f"out/{p.name} isn't a plain file (links are refused)")
    if kind == "value" and path.stat().st_size > MAX_VALUE_BYTES:
        raise PortError(
            f"out/{path.name} is over {MAX_VALUE_BYTES // 1024} KB: "
            "give a table or files for more than one value"
        )


# -- what a run was started with ---------------------------------------------------


def given_at_start(wf: Any, given: dict[str, Any], store: PortStore) -> dict[str, Port]:
    """The workflow's `inputs` as ports: what was given, else a value's
    `default`. Files are stored files (`{sha256, filename, size}`), read by
    hash when a step gets them; one nobody gave is no port."""
    out: dict[str, Port] = {}
    for name, spec in (wf.inputs or {}).items():
        value = given.get(name)
        if spec.type == "value":
            value = spec.default if value is None else value
            if value is not None:
                text = str(value).lower() if isinstance(value, bool) else str(value)
                out[name] = store.put_value(name, text)
        elif spec.type == "files" and isinstance(value, list) and value:
            out[name] = _files_port(name, value)
    return out


def _files_port(name: str, refs: list[dict[str, Any]]) -> Port:
    """Stored files as one folder; two of the same name are both kept."""
    files: dict[str, FileResource] = {}
    for ref in refs:
        base = Path(plain_name(str(ref["filename"])))
        rel, n = f"{name}/{base}", 1
        while rel in files:
            n += 1
            rel = f"{name}/{base.stem}-{n}{base.suffix}"
        files[rel] = stored_file(rel, ref)
    return files_port(name, files.values())


def plain_name(filename: str) -> str:
    """A stored file's name as a file here: its last part, and never a folder."""
    base = re.split(r"[\\/]", filename)[-1].replace("\0", "")
    return base if base not in ("", ".", "..") else "file"


def stored_file(rel: str, ref: Mapping[str, Any]) -> FileResource:
    """A stored file (`{sha256, filename, size}`) at `rel`: named by its hash,
    its bytes read when a step gets it."""
    media = mimetypes.guess_type(rel)[0] or ""
    return FileResource(rel, str(ref["sha256"]), int(ref.get("size") or 0), media)


def files_port(name: str, files: Iterable[FileResource]) -> Port:
    """A Files port of these files, each at `<name>/...`."""
    kept = tuple(sorted(files, key=lambda f: f.path))
    sha = _listing_hash((f.path[len(name) + 1 :], f.sha256) for f in kept)
    return Port(name, "files", sha, kept)


# -- as the run's page and a Try keep them -------------------------------------------


def renamed(port: Port, name: str) -> Port:
    """The same port under another name: a step gets it as its slot's."""

    def at(f: FileResource) -> FileResource:
        return replace(f, path=name + f.path[len(port.name) :])

    types = at(port.types_file) if port.types_file else None
    files = tuple(at(f) for f in port.files)
    return replace(port, name=name, files=files, types_file=types)


def summary(port: Port, store: PortStore) -> dict[str, Any]:
    """A port in a few words for the run's page: what it is, its hash and how
    much it holds, never its content (a value's text is shown, cut short)."""
    out: dict[str, Any] = {"kind": port.kind, "sha256": port.sha256}
    if port.kind == "value":
        out["value"] = read_value(store.path(port.sha256))[:VALUE_SHOWN]
        return out
    out["bytes"] = sum(f.size for f in port.files)
    if port.kind == "files":
        return {**out, "count": len(port.files)}
    with store.path(port.files[0].sha256).open(encoding="utf-8", newline="") as f:
        out["count"] = max(0, sum(1 for row in csv_rows(f) if row) - 1)
    return {**out, "columns": [c for c, _ in port.types]}


# -- the store -------------------------------------------------------------------


class PortStore:
    """The files of ports kept by their own sha256: `<root>/<sha256>`, each
    written whole or not at all. `fetch(sha256, dest)` gets one kept somewhere
    else (the project's stored files, another run's store) when it is asked for."""

    def __init__(
        self, root: Path, fetch: Callable[[str, Path], None] | None = None
    ) -> None:
        self.root = root
        self._fetch = fetch

    @contextmanager
    def workspace(self) -> Iterator[Path]:
        """An empty folder beside what is kept, gone when the block ends."""
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".work-") as side:
            yield Path(side)

    def has(self, sha256: str) -> bool:
        return (self.root / sha256).is_file()

    def path(self, sha256: str) -> Path:
        """The file `sha256` on this machine, fetched when it isn't here yet."""
        if not self.has(sha256):
            if self._fetch is None:
                raise PortError("A file this step gets is no longer kept")
            get = self._fetch
            self._keep(sha256, lambda tmp: get(sha256, tmp))
        return self.root / sha256

    def _keep(self, sha256: str, write: Callable[[Path], object]) -> str:
        if not self.has(sha256):
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.root / f".put-{uuid.uuid4().hex}"
            try:
                write(tmp)
                tmp.replace(self.root / sha256)
            finally:
                tmp.unlink(missing_ok=True)
        return sha256

    def put(self, side: Path, port: Port) -> None:
        """Keep every file of `port`, as `read_port(side, ...)` read it."""
        if port.kind == "value":
            self.put_value(port.name, read_value(side / port.files[0].path))
            return
        for f in port.all_files:
            self.put_file(side / f.path, f.sha256)

    def put_file(self, path: Path, sha256: str | None = None) -> str:
        return self._keep(
            sha256 or sha256_of(path), lambda tmp: shutil.copyfile(path, tmp)
        )

    def put_bytes(self, data: bytes) -> str:
        sha = hashlib.sha256(data).hexdigest()
        return self._keep(sha, lambda tmp: tmp.write_bytes(data))

    def put_value(self, name: str, value: str) -> Port:
        self.put_bytes((value + "\n").encode("utf-8"))
        return _value_port(name, value)
