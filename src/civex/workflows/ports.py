"""A step's ports on disk: the one path rule, reading and writing each kind,
their hashes, and the store that keeps them by hash.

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

import csv
import hashlib
import json
import mimetypes
import os
import shutil
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from itertools import batched
from pathlib import Path
from typing import Any, Protocol

from civex.domain.coerce import coerce_cell
from civex.domain.crosswalk.frictionless import (
    DATAPACKAGE_JSON,
    FileResource,
    Port,
    port_package,
)
from civex.domain.table_import import infer_dtype
from civex.services.release_package import sha256_of
from civex.services.table_files import write_table as _write_csv

KINDS = ("table", "files", "value")
DTYPES = ("integer", "float", "boolean", "date", "datetime", "string", "file")
TYPES_SUFFIX = ".types.csv"
TYPES_COLUMNS = ["name", "dtype"]
#: What a step may leave in `out/` beside its gives, read by the executor.
RESERVED = ("failed.csv", "warnings.txt", DATAPACKAGE_JSON)
#: Rows a missing `.types.csv` is guessed from.
GUESS_ROWS = 1000


class PortError(ValueError):
    """A port that isn't there or isn't what it says, in plain words."""


class Slot(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def required(self) -> bool: ...


class Gives(Protocol):
    @property
    def gives(self) -> Sequence[Slot]: ...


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
    _write_types(path, dtypes)
    batches = (list(b) for b in batched(rows, 500))
    return _write_csv(path, "csv", list(dtypes), batches, newline="\n")


def _write_types(path: Path, dtypes: dict[str, str]) -> None:
    types = [{"name": c, "dtype": d} for c, d in dtypes.items()]
    _write_csv(types_path(path), "csv", TYPES_COLUMNS, [types], newline="\n")


def read_types(path: Path) -> dict[str, str]:
    """A table's columns and dtypes, from its `.types.csv`, checked against
    the csv's own header."""
    with types_path(path).open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        if next(reader, None) != TYPES_COLUMNS:
            raise PortError(f"{types_path(path).name} starts with: name,dtype")
        dtypes = {row[0]: row[1] for row in reader if row}
    for column, dtype in dtypes.items():
        if dtype not in DTYPES:
            raise PortError(f"{types_path(path).name}: {dtype!r} is not a dtype.")
    if list(dtypes) != _header(path):
        raise PortError(f"{types_path(path).name} names other columns than {path.name}")
    return dtypes


def read_rows(path: Path, dtypes: dict[str, str] | None = None) -> Iterator[dict]:
    """A table's rows, a row at a time, each cell as its column's dtype holds
    it (`coerce_cell`); an empty cell is None."""
    dtypes = dtypes if dtypes is not None else read_types(path)
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for n, row in enumerate(reader, start=2):
            try:
                yield {
                    c: None if row.get(c) in ("", None) else coerce_cell(row[c], d)
                    for c, d in dtypes.items()
                }
            except ValueError as e:
                raise PortError(f"{path.name}, line {n}: {e}") from None


def _header(path: Path) -> list[str]:
    with path.open(encoding="utf-8", newline="") as f:
        return next(csv.reader(f), [])


def _guess_types(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        head = [row for _, row in zip(range(GUESS_ROWS), reader)]
        columns = list(reader.fieldnames or [])
    out = {}
    for c in columns:
        dtype = infer_dtype([row.get(c) for row in head])
        out[c] = dtype if dtype in DTYPES else "string"
    _write_types(path, out)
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


def read_port(side: Path, name: str, kind: str) -> Port:
    """Port `name` as it is under `side`, with its hash and the files it is
    made of (paths relative to `side`)."""
    path = port_path(side, name, kind)
    rel = path.relative_to(side).as_posix()
    if kind == "value":
        value = (read_value(path) + "\n").encode("utf-8")
        f = _resource(path, rel)
        return Port(name, kind, hashlib.sha256(value).hexdigest(), (f,))
    if kind == "table":
        dtypes = read_types(path)
        table = _resource(path, rel)
        types = _resource(
            types_path(path), types_path(path).relative_to(side).as_posix()
        )
        sha = _listing_hash([("csv", table.sha256), ("types", types.sha256)])
        return Port(name, kind, sha, (table,), tuple(dtypes.items()))
    if path.is_symlink() or not path.is_dir():
        raise PortError(f"{rel} is not a folder")
    files = tuple(
        _resource(p, p.relative_to(side).as_posix())
        for p in sorted(path.rglob("*"))
        if p.is_symlink() or p.is_file()
    )
    sha = _listing_hash((f.path[len(rel) + 1 :], f.sha256) for f in files)
    return Port(name, kind, sha, files)


def write_manifest(side: Path, ports: Iterable[Port]) -> Path:
    """`datapackage.json` under `side`, generated from the ports."""
    dest = side / DATAPACKAGE_JSON
    dest.write_text(json.dumps(port_package(ports), indent=1, ensure_ascii=False))
    return dest


# -- reading what a step gave ----------------------------------------------------


@dataclass
class Outputs:
    ports: dict[str, Port] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def read_outputs(
    interface: Gives, out_dir: Path, store: PortStore | None = None
) -> Outputs:
    """The declared gives a step left in `out_dir` (kept in `store` when
    given). A missing required give is an error; a file the step didn't
    declare is a warning, never a product."""
    out = Outputs()
    claimed = set(RESERVED)
    for slot in interface.gives:
        path = port_path(out_dir, slot.name, slot.kind)
        claimed.add(path.name)
        if slot.kind == "table":
            claimed.add(types_path(path).name)
        if not (path.exists() or path.is_symlink()):
            if slot.required:
                raise PortError(f"The step gave no {slot.name}: write out/{path.name}")
            continue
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


# -- the store -------------------------------------------------------------------


class PortStore:
    """Ports kept by hash: `<root>/<sha256>/` holds one port, laid out as a
    side whose port is called `port`. Written whole or not at all."""

    NAME = "port"

    def __init__(self, root: Path) -> None:
        self.root = root

    def has(self, sha256: str) -> bool:
        return (self.root / sha256).is_dir()

    def put(self, side: Path, port: Port) -> str:
        if not self.has(port.sha256):
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = Path(tempfile.mkdtemp(dir=self.root, prefix=".put-"))
            _copy(side, port.name, tmp, self.NAME, port.kind)
            try:
                os.rename(tmp, self.root / port.sha256)
            except OSError:  # put by someone else meanwhile: same content
                shutil.rmtree(tmp, ignore_errors=True)
        return port.sha256

    def stage(self, sha256: str, kind: str, side: Path, name: str) -> None:
        """Put the kept port at its path under `side` (a step's `in/`)."""
        if not self.has(sha256):
            raise PortError(f"No port {sha256} is kept here")
        _copy(self.root / sha256, self.NAME, side, name, kind)


def _copy(src: Path, src_name: str, dst: Path, dst_name: str, kind: str) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    source, dest = port_path(src, src_name, kind), port_path(dst, dst_name, kind)
    if kind == "files":
        shutil.copytree(source, dest, symlinks=True)
        return
    if kind == "value":  # as its hash has it: one trailing newline
        write_value(dest, read_value(source))
        return
    shutil.copyfile(source, dest)
    if kind == "table":
        shutil.copyfile(types_path(source), types_path(dest))
