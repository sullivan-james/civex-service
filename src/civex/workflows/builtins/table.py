"""`civex/table`: a table from a CSV, TSV or Excel file (`read_table`)."""

from __future__ import annotations

import logging
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from civex.domain.coerce import MAX_INT
from civex.domain.crosswalk.frictionless import Port
from civex.domain.exceptions import ValidationError
from civex.domain.table_import import infer_dtype
from civex.workflows import ports
from civex.workflows.builtins import Call

log = logging.getLogger(__name__)

# Names that can be written in place of a separator, because a literal tab is
# awkward in YAML (and invisible in a config file).
_NAMED = {
    "comma": ",",
    "tab": "\t",
    "semicolon": ";",
    "pipe": "|",
    "space": " ",
    "colon": ":",
}
# What `auto` chooses between.
AUTO_DELIMITERS = [",", "\t", ";", "|"]
# How many lines of the file decide which separator it uses.
_SAMPLE_LINES = 10


def resolve_delimiter(token: str, *, single_char: bool = True) -> str:
    """The separator a workflow wrote: the character itself, a name (`tab`,
    `comma`, ...), or the two characters `\\t`. With `single_char=False` any
    other string is passed through unchanged, as pandas has always accepted
    (`||`, or a regular expression); the separators of a `delimiters` list must
    each be one character, since it is the file's own lines that choose between
    them."""
    if token == "\\t":
        return "\t"
    named = _NAMED.get(token.strip().lower())
    if named is not None:
        return named
    if len(token) == 1 or not single_char:
        return token
    raise ValueError(
        f"'{token}' is not a single separator character. Use one character, or "
        f"one of: {', '.join(_NAMED)}."
    )


def _count_outside_quotes(line: str, ch: str) -> int:
    """How many times `ch` separates fields in `line`: occurrences inside a
    double-quoted field don't count."""
    count, quoted = 0, False
    for c in line:
        if c == '"':
            quoted = not quoted
        elif c == ch and not quoted:
            count += 1
    return count


def detect_delimiter(text: str, candidates: list[str]) -> str:
    """The candidate separator this text actually uses.

    The first lines are looked at: a separator used by the file splits every
    line into the same number of fields, so the best candidate is the one that
    appears the same (non-zero) number of times on every sampled line, then the
    one that appears most, then the one listed first. A file that uses none of
    them (a single column) gets the first candidate.
    """
    lines = [ln for ln in text.splitlines() if ln.strip()][:_SAMPLE_LINES]
    if not lines or len(candidates) == 1:
        return candidates[0]

    def score(i_ch: tuple[int, str]) -> tuple[int, int, int]:
        i, ch = i_ch
        counts = [_count_outside_quotes(ln, ch) for ln in lines]
        steady = len(set(counts)) == 1 and counts[0] > 0
        return (1 if steady else 0, min(counts), -i)

    best = max(enumerate(candidates), key=score)
    return best[1] if score(best)[1] > 0 else candidates[0]


@dataclass(frozen=True)
class Reading:
    """How a table file is read: `civex/table`'s settings (its `step.yaml`
    says what each does)."""

    delimiter: str = "auto"
    delimiters: list[str] | None = None
    merge_delimiters: bool | None = None
    encoding: str = "utf-8"
    sheet: str | None = None
    as_text: bool = False
    skip_rows: int = 0
    max_rows: int | None = None
    only_columns: list[str] | None = None


def step(call: Call) -> dict[str, Port]:
    files = call.files("files")
    if not files:
        raise ValidationError("There is no file to read a table from.")
    reading = Reading(**call.config)
    frames = [
        read_table(call.path(sha), PurePosixPath(rel).name, reading)
        for rel, sha in sorted(files.items())
    ]
    if len(frames) > 1:
        import pandas as pd

        frames = [pd.concat(frames, ignore_index=True)]
    df = frames[0]
    df.columns = [str(c) for c in df.columns]
    if not df.columns.is_unique:
        raise ValidationError("Two columns have the same heading: rename one.")
    dtypes = {c: _dtype_of(df[c], reading.as_text) for c in df.columns}
    rows = (
        {c: _value(v) for c, v in zip(df.columns, row)}
        for row in df.itertuples(index=False, name=None)
    )
    ports.write_table(ports.port_path(call.out, "table", "table"), dtypes, rows)
    n = len(files)
    call.said.append(
        f"Read {len(df):,} row{'' if len(df) == 1 else 's'} and {len(dtypes)} "
        f"column{'' if len(dtypes) == 1 else 's'} from "
        + (PurePosixPath(*files).name if n == 1 else f"{n} files")
    )
    return {}


def _value(v: Any) -> Any:
    import pandas as pd

    if pd.isna(v):
        return None
    v = v.item() if hasattr(v, "item") else v
    if isinstance(v, float) and v.is_integer() and abs(v) < MAX_INT:
        return int(v)  # 12.0, in a column with blanks
    return v


def _dtype_of(column: Any, as_text: bool) -> str:
    """The port type of a column pandas read: its own when it has one, else
    what its text looks like (dates and times)."""
    kind = column.dtype.kind
    if as_text:
        return "string"
    held = column.dropna()
    if kind == "b":
        return "boolean"
    if kind in "iu":
        return "integer"
    if kind == "f":
        whole = len(held) > 0 and ((held % 1 == 0) & (held.abs() < MAX_INT)).all()
        return "integer" if whole else "float"
    if kind == "M":
        return "datetime"
    dtype = infer_dtype([str(v) for v in held])
    return dtype if dtype in ("date", "datetime", "boolean") else "string"


_EXCEL = (".xlsx", ".xlsm", ".xls")


def _options(pd: Any, config: Any) -> dict[str, Any]:
    """What `config` asks of the reader, in pandas' words, the same for text
    and Excel files."""
    opts: dict[str, Any] = {}
    if config.as_text:
        opts.update(dtype=str, keep_default_na=False)
    # Rows to skip and to read are counted in rows of data, never in lines of
    # the file (a text file may have blank lines, which hold no row): see
    # `_read_part`. Excel rows are rows already, blank ones included.
    if config.only_columns:
        wanted = set(config.only_columns)
        opts["usecols"] = lambda name: str(name) in wanted
    return opts


#: Rows of a text file passed over at a time when skipping to a part.
_SKIP_CHUNK = 50_000


def _read_part(pd: Any, read: Any, config: Any) -> Any:
    """The rows `skip_rows` to `skip_rows + max_rows` of a text file. The parser
    drops blank lines, so rows are counted as it hands them over, not by line:
    skipping by line would shift every part after a blank line."""
    if not config.skip_rows:
        return read(nrows=config.max_rows)
    columns = read(nrows=0).columns
    frames: list[Any] = []
    with read(chunksize=_SKIP_CHUNK) as reader:
        skipped, taken = 0, 0
        limit = config.max_rows
        while limit is None or taken < limit:
            if skipped < config.skip_rows:
                size = min(config.skip_rows - skipped, _SKIP_CHUNK)
            else:
                size = _SKIP_CHUNK if limit is None else min(limit - taken, _SKIP_CHUNK)
            try:
                chunk = reader.get_chunk(size)
            except StopIteration:
                break
            if skipped < config.skip_rows:
                skipped += len(chunk)
            else:
                frames.append(chunk)
                taken += len(chunk)
    if not frames:
        return pd.DataFrame(columns=columns)
    return pd.concat(frames, ignore_index=True)


def resolve_delimiters(config: Any, text: str) -> tuple[list[str], bool]:
    """The separators a text file is read with, and whether a run of them counts
    as one. `delimiters` as written; else `delimiter` (a single one), or when
    that is `auto` the one of comma, tab or semicolon the file's own lines use.
    The one-separator case is the same list with one element."""
    if config.delimiters:
        delims = [resolve_delimiter(t, single_char=False) for t in config.delimiters]
    elif config.delimiter.strip().lower() == "auto":
        delims = [detect_delimiter(text, AUTO_DELIMITERS)]
    else:
        delims = [resolve_delimiter(config.delimiter, single_char=False)]
    merge = config.merge_delimiters
    return delims, (" " in delims) if merge is None else merge


_UNIT = "\x1f"  # what every separator becomes: a character a table doesn't hold


def unify_delimiters(src: Any, dst: Any, delims: list[str], merge: bool) -> None:
    """Copy lines from `src` to `dst` with each separator outside double quotes
    turned into one character, a run of them into a single one when `merge`
    (and a line's leading and trailing separators dropped)."""
    tokens = sorted(delims, key=len, reverse=True)
    quoted = False
    for line in src:
        out: list[str] = []
        i, n, after_sep = 0, len(line), False
        while i < n:
            c = line[i]
            if c == '"':
                quoted = not quoted
            elif not quoted:
                token = next((t for t in tokens if line.startswith(t, i)), None)
                if token:
                    i += len(token)
                    if not (merge and (after_sep or not out)):
                        out.append(_UNIT)
                    after_sep = True
                    continue
            out.append(c)
            after_sep = False
            i += 1
        text = "".join(out)
        if merge:
            body = text.rstrip("\r\n")
            text = body.rstrip(_UNIT) + text[len(body) :]
        dst.write(text)


@contextmanager
def unified_source(
    path: Any, encoding: str, delims: list[str], merge: bool
) -> Iterator[tuple[Any, str]]:
    """What `read_csv` reads, and its `sep`: the file itself for one
    one-character separator, else a copy with every separator made one."""
    if len(delims) == 1 and len(delims[0]) == 1 and not merge:
        yield path, delims[0]
        return
    # Closed before it is read: Windows will not open a file by name while
    # another handle to it is open.
    fd, name = tempfile.mkstemp(suffix=".txt")
    try:
        with (
            open(fd, "w", encoding="utf-8") as tmp,
            open(path, encoding=encoding, errors="replace", newline="") as src,
        ):
            unify_delimiters(src, tmp, delims, merge)
        yield name, _UNIT
    finally:
        os.unlink(name)


def _sample_text(path: Any, encoding: str) -> str:
    """The first part of a text file, enough to tell its separator."""
    with open(path, encoding=encoding, errors="replace") as f:
        return f.read(65536)


def read_table(path: Path, filename: str, config: Reading) -> Any:
    """The table in the file at `path`, named `filename`, as a DataFrame. The
    one reader: the Table step's and the import wizard's."""
    try:
        import pandas as pd
    except ImportError:
        raise ImportError(
            "Reading a table needs pandas: pip install 'civex[workflows]'"
        ) from None
    try:
        opts = _options(pd, config)
        if filename.lower().endswith(_EXCEL):
            try:
                extra: dict[str, Any] = {}
                if config.skip_rows:
                    extra["skiprows"] = range(1, config.skip_rows + 1)
                if config.max_rows is not None:
                    extra["nrows"] = config.max_rows
                return pd.read_excel(
                    path, sheet_name=config.sheet or 0, engine=None, **opts, **extra
                )
            except ImportError as e:
                raise ValidationError(
                    f"'{filename}' is an Excel file this computer can't read yet "
                    f"({e}). Save it as .xlsx or CSV."
                ) from e
            except ValueError as e:
                raise ValidationError(f"Could not read '{filename}': {e}") from e
        # utf-8-sig drops a byte-order mark, which would otherwise end up
        # glued to the first column's name.
        encoding = (
            "utf-8-sig"
            if config.encoding.lower() in ("utf-8", "utf8")
            else config.encoding
        )
        text = _sample_text(path, encoding)
        delims, merge = resolve_delimiters(config, text)
        log.debug("Read '%s' as separated by %r", filename, delims)
        with unified_source(path, encoding, delims, merge) as (source, sep):
            return _read_part(
                pd,
                lambda **kw: pd.read_csv(
                    source, sep=sep, encoding=encoding, **opts, **kw
                ),
                config,
            )
    except UnicodeDecodeError as e:
        raise ValidationError(
            f"Could not decode '{filename}' as {config.encoding}: {e}"
        ) from e
    except pd.errors.EmptyDataError as e:
        raise ValidationError(f"'{filename}' has no data to read") from e
    except pd.errors.ParserError as e:
        raise ValidationError(f"Could not read '{filename}' as a table: {e}") from e
