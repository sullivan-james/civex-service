"""`split:` one step run many times, each on a part of its table.

The table is cut into chunks of rows, each a table port of its own (`cut`), and
what the chunks gave is put back together in their order (`joined`): tables one
after another, files in one folder. A value can't be: there would be one per
chunk.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterator, Sequence
from itertools import batched, chain
from typing import TextIO

from civex.domain.crosswalk.frictionless import FileResource, Port
from civex.services.table_files import csv_rows
from civex.workflows import ports
from civex.workflows.definition import Split, chunk_count


def cut(port: Port, split: Split, store: ports.PortStore) -> list[Port]:
    """The table `port` in chunks; one empty chunk when it has no rows, so what
    the step gives still has its columns."""
    source = store.path(port.files[0].sha256)
    rows = ports.summary(port, store)["count"]
    try:
        count = max(1, chunk_count(split, rows))
    except ValueError as e:
        raise ports.PortError(str(e)) from None
    if count == 1:
        return [port]
    size = 1 if split == "row" else split.rows  # type: ignore[union-attr]
    out: list[Port] = []
    with source.open(encoding="utf-8", newline="") as f:
        reader = csv_rows(f)
        head = next(reader)
        for part in batched((r for r in reader if r), size):

            def write(to: TextIO, part: Sequence[list[str]] = part) -> None:
                csv.writer(to, lineterminator="\n").writerows([head, *part])

            out.append(_table(port.name, dict(port.types), write, store))
    return out


def joined(gave: list[dict[str, Port]], store: ports.PortStore) -> dict[str, Port]:
    """What the chunks gave, in their order, as one step's."""
    if len(gave) == 1:
        return gave[0]
    out: dict[str, Port] = {}
    for name in dict.fromkeys(chain.from_iterable(gave)):
        parts = [g[name] for g in gave if name in g]
        if parts[0].kind == "value":
            raise ports.PortError(
                f"'{name}' is a value: a step split into chunks gives tables or files"
            )
        join = _tables if parts[0].kind == "table" else _folders
        out[name] = join(name, parts, store)
    return out


def _folders(name: str, parts: list[Port], store: ports.PortStore) -> Port:
    files: dict[str, FileResource] = {}
    for f in chain.from_iterable(p.files for p in parts):
        if files.setdefault(f.path, f).sha256 != f.sha256:
            raise ports.PortError(
                f"Two chunks gave a different out/{f.path}: name each chunk's files "
                "apart (CIVEX_CHUNK is its number)"
            )
    return ports.files_port(name, files.values())


def _tables(name: str, parts: list[Port], store: ports.PortStore) -> Port:
    columns = [c for c, _ in parts[0].types]
    for p in parts:
        if [c for c, _ in p.types] != columns:
            raise ports.PortError(
                f"The chunks gave '{name}' with different columns: every chunk gives "
                "the same ones"
            )
    # A chunk with no rows says nothing of its columns' types.
    holding = [p for p in parts if ports.summary(p, store)["count"]] or parts[:1]
    dtypes = {c: _wider({dict(p.types)[c] for p in holding}) for c in columns}

    def rows() -> Iterator[list[str]]:
        for p in parts:
            with store.path(p.files[0].sha256).open(encoding="utf-8", newline="") as f:
                reader = csv_rows(f)
                next(reader, None)
                yield from (r for r in reader if r)

    def write(to: TextIO) -> None:
        csv.writer(to, lineterminator="\n").writerows(chain([columns], rows()))

    return _table(name, dtypes, write, store)


def _wider(dtypes: set[str]) -> str:
    if len(dtypes) == 1:
        return next(iter(dtypes))
    return "float" if dtypes == {"integer", "float"} else "string"


def _table(
    name: str,
    dtypes: dict[str, str],
    write: Callable[[TextIO], None],
    store: ports.PortStore,
) -> Port:
    with store.workspace() as side:
        path = ports.port_path(side, name, "table")
        with path.open("w", encoding="utf-8", newline="") as f:
            write(f)
        ports.write_types(path, dtypes)
        port = ports.read_port(side, name, "table")
        store.put(side, port)
    return port
