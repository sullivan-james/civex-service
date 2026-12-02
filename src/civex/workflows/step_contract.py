"""The step contract: how a step that is a program, not a built-in, is called.

The request and answer are language-neutral JSON between civex and whoever
runs the step (`StepRunner`); a `run:` step itself is shell commands, which see
the request as environment variables and files (`$CIVEX_RECORDS`, ...) and
answer with the `civex` command or files in `$CIVEX_OUT`.

Request (one JSON document on stdin)::

    {"contract": 1,
     "records": [{"id": "...", "schema": "sample",
                  "fields": {"name": "x", "audio": {"filename": "a.wav", ...}},
                  "files": {"audio": "in/<id>/a.wav"}}],
     "params": {...}, "inputs": {...},
     "context": {"workflow": "w", "step": "s", "run_id": "..." | null,
                 "trigger": "...", "root": "/where/the/work/folder/is",
                 "network": "none" | [hosts],
                 "resources": {"cpu": 2, "memory": "2g", "timeout": 600,
                               "scratch": "5g"}}}   # only what the workflow set

File paths are relative to `context.root`; the step may read `in/` and write
only under `out/`. Response (one JSON document on stdout; stderr is a log)::

    {"set":    {"<record id>": {"<field>": value}},
     "create": [{"schema": "...", "collection": "..." | null,
                 "fields": {...}, "parent": "<record id>" | null}],
     "files":  [{"record": "<id>", "field": "<file field>",
                 "path": "<relative to out/>", "filename": "..." | null}],
     "log":    ["..."],
     "delete": ["<record id>"]}   # records of this request, removed after the step

A step with `run` commands (a shell step) answers with its log: the commands'
output, pass or fail by exit code. What it changes it says with the `civex`
command or plain files in `$CIVEX_OUT` (`workflows.step_cli` defines them): the
host reads them after the step as the same answer. What the step gets is files
too (`gets/`, `$CIVEX_IN`: `stage_gets`), and what it gives is a file, a CSV or a
folder in `$CIVEX_OUT` for each name in `outputs:`. A
shell or script step's request also carries `workspace` ({files, script}, `civex.workflows.workspace`):
the workflow's own files for the runner to check out into the step's working
directory.

Pure data in and out; `civex.workflows.step_runner` runs a step, and
`execute_step` here stages the files, asks a `StepRunner` and applies (or, for
a preview, only returns) what came back.
"""

from __future__ import annotations

import json
import re
import shutil
from contextlib import nullcontext
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from collections.abc import Callable, Generator, Iterator
from typing import Any, Protocol

from civex.domain.exceptions import StepContractError, StepExecutionError
from civex.domain.permissions import WRITE_RECORDS
from civex.workflows import step_cli, step_find
from civex.workflows.step_files import folder_size, is_safe_output

CONTRACT_VERSION = 1
_MAX_LOG_LINES = 1000  # of a step's log kept
_MAX_LOG_LINE = 2000  # characters of each


@dataclass
class StepRecord:
    """One record handed to a step: its fields as stored (a file field holds
    `{sha256, filename, size, ...}`) and, for each file field staged, the path
    of the file relative to `context.root`."""

    id: str
    schema: str
    fields: dict[str, Any]
    files: dict[str, str] = field(default_factory=dict)
    # Fields of records above this one (the step's `context`), and the files of
    # its `lookup`s, as paths relative to `context.root`.
    context: dict[str, Any] = field(default_factory=dict)
    lookup: dict[str, str] = field(default_factory=dict)


@dataclass
class StepContext:
    """Where and what the step runs for. `root` is the work folder as the
    step sees it (`in/` read-only inputs, `out/` for output files); `network`
    is "none" or the hosts the step may reach."""

    workflow: str
    step: str
    root: str
    out: str = "out"  # the folder (under root) this request writes to
    run_id: str | None = None
    trigger: str | None = None
    network: str | list[str] = "none"


@dataclass
class StepRequest:
    records: list[StepRecord]
    context: StepContext
    params: dict[str, Any] = field(default_factory=dict)
    inputs: dict[str, Any] = field(default_factory=dict)
    contract: int = CONTRACT_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_STR = {"type": "string"}
_OBJ = {"type": "object"}

#: JSON Schema (draft 2020-12) of the request a step reads from stdin.
REQUEST_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "civex step request",
    "type": "object",
    "required": ["contract", "records", "params", "inputs", "context"],
    "properties": {
        "contract": {"const": CONTRACT_VERSION},
        "records": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "schema", "fields", "files"],
                "properties": {
                    "id": _STR,
                    "schema": _STR,
                    "fields": _OBJ,
                    "files": {"type": "object", "additionalProperties": _STR},
                    "context": _OBJ,
                    "lookup": {"type": "object", "additionalProperties": _STR},
                },
            },
        },
        "params": _OBJ,
        "inputs": _OBJ,
        "context": {
            "type": "object",
            "required": ["workflow", "step", "root"],
            "properties": {
                "workflow": _STR,
                "step": _STR,
                "root": _STR,
                "out": _STR,
                "run_id": {"type": ["string", "null"]},
                "trigger": {"type": ["string", "null"]},
                "network": {
                    "oneOf": [
                        {"const": "none"},
                        {"type": "array", "items": _STR},
                    ]
                },
            },
        },
    },
}

#: JSON Schema of the answer a step writes to stdout.
RESPONSE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "civex step response",
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "contract": {"const": CONTRACT_VERSION},
        "set": {"type": "object", "additionalProperties": _OBJ},
        "create": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["schema"],
                "properties": {
                    "schema": _STR,
                    "collection": {"type": ["string", "null"]},
                    "fields": _OBJ,
                    "parent": {"type": ["string", "null"]},
                },
            },
        },
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["record", "field", "path"],
                "properties": {
                    "record": _STR,
                    "field": _STR,
                    "path": {**_STR, "description": "relative to out/"},
                    "filename": {"type": ["string", "null"]},
                },
            },
        },
        "log": {"type": "array", "items": _STR},
        "delete": {"type": "array", "items": _STR},
    },
}


class StepRunner(Protocol):
    """Runs one non-built-in step. A host supplies its own through
    `Project.step_runner` (to run it somewhere else, under other limits);
    civex's default is `step_runner.LocalStepRunner`.

    `request` is the JSON-able request above. Its file paths are relative to
    `work`, the folder holding `in/` (staged inputs) and `out/` (where the step
    writes); the runner sets `context.root` to where `work` is as the step sees
    it. `spec` is the step's `run:` block (`workflows.definition.StepRun`).
    Returns the parsed response; raises `StepExecutionError` (or a subclass,
    `StepTimeoutError` for a step that outran `timeout`) on failure.
    """

    def run(
        self, spec: Any, request: dict[str, Any], work: Path, timeout: float
    ) -> dict[str, Any]: ...


@dataclass
class StepChanges:
    """What a step asks to change, checked. Nothing is applied by creating one."""

    set: dict[str, dict[str, Any]] = field(default_factory=dict)
    create: list[dict[str, Any]] = field(default_factory=list)
    files: list[dict[str, Any]] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    # Records of the request the step asks to delete (`civex records delete`).
    delete: list[str] = field(default_factory=list)
    # What the step gave for later steps (`$CIVEX_OUT/<name>`: text, or the
    # files of a folder `<name>/`), by the names it declares in `outputs:`.
    outputs: dict[str, Any] = field(default_factory=dict)
    # Names of other things the step left in `$CIVEX_OUT` (scratch).
    undeclared: list[dict[str, Any]] = field(default_factory=list)
    # What the step does to records, summed up when it is applied (never hidden).
    updates: dict[str, Any] | None = None
    # Tables the step gave as `$CIVEX_OUT/<name>.csv`, in the table
    # envelope a later built-in reads (`workflows.io_convert`).
    tables: dict[str, Any] = field(default_factory=dict)
    # What the step flagged (`civex warn`/`civex fail`): [{level: "warn" |
    # "fail", message, record}]. Notes on the run only: they never hold back or
    # undo a record change.
    warnings: list[dict[str, Any]] = field(default_factory=list)
    duration_seconds: float = 0.0
    # What each record was given beyond its own fields: {id: {context, lookup}}
    # (or `skipped`: why a record was left out), for a dry run to show.
    resolved: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "set": self.set,
            "create": self.create,
            "files": self.files,
            "log": self.log,
            "delete": self.delete,
            "outputs": self.outputs,
            "warnings": self.warnings,
            "duration_seconds": self.duration_seconds,
            "resolved": self.resolved,
        }

    def absorb(self, other: StepChanges) -> None:
        """`other`'s changes after this one's (a field set twice keeps the later)."""
        for rid, fields in other.set.items():
            self.set.setdefault(rid, {}).update(fields)
        self.create += other.create
        self.files += other.files
        self.log += other.log
        self.delete += [i for i in other.delete if i not in self.delete]
        self.outputs.update(other.outputs)
        self.warnings += other.warnings
        self.tables.update(other.tables)

    def counts(self) -> dict[str, int]:
        return {
            "records_set": len(self.set),
            "records_created": len(self.create),
            "records_deleted": len(self.delete),
            "files": len(self.files),
        }


def given_ids(request: dict[str, Any]) -> set[str]:
    """The ids a step may name: its records, and the children staged for it
    (`request["child_ids"]`, set by `stage_children`)."""
    return {r["id"] for r in request["records"]} | set(request.get("child_ids") or [])


def parse_response(raw: Any, request: dict[str, Any]) -> StepChanges:
    """The response as `StepChanges`, or StepContractError saying what is
    wrong. A step may only name records it was given."""
    if not isinstance(raw, dict):
        raise StepContractError("the step's answer must be a JSON object")
    unknown = set(raw) - {
        "set",
        "create",
        "files",
        "log",
        "contract",
        "delete",
        "warn",
        "fail",
    }
    if unknown:
        raise StepContractError(
            f"the step answered with unknown keys: {sorted(unknown)}"
        )
    given = given_ids(request)
    changes = StepChanges()
    sets = raw.get("set") or {}
    if not isinstance(sets, dict):
        raise StepContractError("'set' must map record ids to fields")
    for rid, fields in sets.items():
        if rid.startswith("@"):
            raise StepContractError(
                f"'update' names {rid}: give a new record's fields in its 'create'"
            )
        if rid not in given:
            raise StepContractError(f"'set' names record {rid}, which wasn't given")
        if not isinstance(fields, dict):
            raise StepContractError(f"'set' for record {rid} must be an object")
    changes.set = sets
    creates = raw.get("create") or []
    refs: set[str] = set()  # `@name`s of the records created so far
    for c in creates:
        if not isinstance(c, dict) or not isinstance(c.get("schema"), str):
            raise StepContractError("each 'create' needs a 'kind'")
        if not isinstance(c.get("fields", {}), dict):
            raise StepContractError("'create' fields must be an object")
        parent = c.get("parent")
        if parent is not None and not (
            parent in given or (parent.startswith("@") and parent[1:] in refs)
        ):
            raise StepContractError(
                f"'create' names parent {parent}: not a record of the step, "
                "nor a record created before it"
            )
        if c.get("ref") is not None:
            if c["ref"] in refs:
                raise StepContractError(f"two records are created as '@{c['ref']}'")
            refs.add(str(c["ref"]))
    changes.create = creates
    for f in raw.get("files") or []:
        target = f.get("record") if isinstance(f, dict) else None
        if not isinstance(target, str) or not (
            target in given or (target.startswith("@") and target[1:] in refs)
        ):
            raise StepContractError(
                "each 'attach' must name a record of the step or one it creates"
            )
        if not isinstance(f.get("field"), str) or not isinstance(f.get("path"), str):
            raise StepContractError("each 'files' entry needs 'field' and 'path'")
        p = Path(f["path"])
        if p.is_absolute() or ".." in p.parts:
            raise StepContractError(f"output path '{f['path']}' leaves out/")
        changes.files.append(f)
    log = raw.get("log") or []
    if not isinstance(log, list):
        raise StepContractError("'log' must be a list")
    changes.log = [str(x)[:_MAX_LOG_LINE] for x in log[:_MAX_LOG_LINES]]
    gone = raw.get("delete") or []
    if not isinstance(gone, list) or not all(isinstance(i, str) for i in gone):
        raise StepContractError("'delete' must be a list of record ids")
    for rid in gone:
        if rid not in given:
            raise StepContractError(
                f"'delete' names record {rid}, which wasn't given: a step may "
                "only delete the records it was given"
            )
    changes.delete = list(dict.fromkeys(gone))
    for level in ("warn", "fail"):
        try:
            notes = step_cli._notes(raw, level)
        except step_cli.ChangesError as e:
            raise StepContractError(str(e)) from e
        changes.warnings += [{"level": level, **n} for n in notes]
    return changes


def failure_of(changes: StepChanges) -> str | None:
    """The message of the first `civex fail` a step left, or None."""
    for w in changes.warnings:
        if w["level"] == "fail":
            return str(w["message"])
    return None


def read_step_out(out: Path, request: dict[str, Any]) -> dict[str, Any]:
    """What a step left in its output folder `out` (`civex` command, `set.json`,
    plain files: `workflows.step_cli`), as an answer for `parse_response`. Only
    what concerns the request's records can be attached to."""
    try:
        return step_cli.read_out(out, given_ids(request))
    except step_cli.ChangesError as e:
        raise StepContractError(str(e)) from e


_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
SETS_FOLDER = "sets"  # in the run's folder: where the files a step gave are kept
GETS_FOLDER = "gets"  # in a step's folder: `$CIVEX_IN`
MAX_SET_FILES = 500
MAX_ENV_VALUE = 4096  # the most of a value that is also in `$CIVEX_IN_<NAME>`
_RECORD_DIR = re.compile(r"^[0-9a-fA-F-]{32,36}$")


def _read_csv(path: Path, scratch_dir: Path | None) -> Any:
    """A CSV a step left as a table, with the column types a table read from a
    file gets (numbers, dates and text as pandas infers them), in the form a
    later built-in takes as an input."""
    import pandas as pd

    from civex.workflows.io_convert import to_wire_form

    try:
        df = pd.read_csv(path)
    except Exception as e:  # noqa: BLE001 - said in the step's own words
        raise StepContractError(f"{path.name} isn't a CSV: {e}") from e
    return to_wire_form("table", df, scratch_dir)


def _keep_files(
    folder: Path, keep: Path | None, label: str, name: str
) -> list[dict[str, str]]:
    """The regular files of `folder` (links left out), copied into the run's
    folder so they outlive the step, as `[{name, path}]` there."""
    if keep is None:
        raise StepContractError("this run has nowhere to keep the files a step gives")
    files = sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink())
    if len(files) > MAX_SET_FILES:
        raise StepContractError(
            f"{name}/ holds {len(files)} files: the most is {MAX_SET_FILES}"
        )
    dest = keep / SETS_FOLDER / label / name
    dest.mkdir(parents=True, exist_ok=True)
    got: list[dict[str, str]] = []
    for n, f in enumerate(files):
        target = dest / f"{n}-{f.name}"
        shutil.copyfile(f, target)
        got.append({"name": f.name, "path": str(target)})
    return got


def read_step_outputs(
    out: Path, declared: list[str], keep: Path | None, label: str
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """What a step gave in `$CIVEX_OUT`, one thing for each name it declares
    (`outputs:`): `<name>.csv` is a table, a folder `<name>/` a set of files, a
    file `<name>` a value (text). Returns `(values and sets, tables,
    undeclared)`: the names of other things it left (scratch, which no step
    reads, named so the editor can offer to declare them). A declared name that
    isn't there is not found here: the caller says which."""
    values: dict[str, Any] = {}
    tables: dict[str, Any] = {}
    if not out.is_dir():
        return values, tables, []
    for name in declared:
        csv, here = out / f"{name}.csv", out / name
        if csv.is_file() and not csv.is_symlink():
            tables[name] = _read_csv(csv, keep)
        elif here.is_dir() and not here.is_symlink():
            values[name] = _keep_files(here, keep, label, name)
        elif here.is_file() and not here.is_symlink():
            if here.stat().st_size > step_cli.MAX_OUTPUT_VALUE:
                raise StepContractError(
                    f"output '{name}' is over {step_cli.MAX_OUTPUT_VALUE // 1024} KB: "
                    "give a table or a file for more than text"
                )
            try:
                values[name] = here.read_text("utf-8").rstrip("\r\n")
            except UnicodeDecodeError as e:
                raise StepContractError(f"output '{name}' isn't text: {e}") from e
    reserved = {step_cli.CHANGES, step_cli.SET_FILE, step_cli.FILES_DIR}
    other = [
        d
        for child in sorted(out.iterdir())
        if child.name not in reserved
        and not child.name.startswith(".")
        and not _RECORD_DIR.match(child.name)
        and not child.is_symlink()
        and (d := describe_result(child)) is not None
        and d["name"] not in declared
    ]
    return values, tables, other


def describe_result(path: Path) -> dict[str, Any] | None:
    """What a thing a step left in `$CIVEX_OUT` would be as a result, guessed from
    its shape: a `.csv` is a table, a folder is files, short text is a value.
    `{name, file, kind, preview, size, adoptable}` (adoptable: the name can be
    declared), or None for what is neither (a link, a special file). Read a part
    at a time."""
    if path.is_symlink():
        return None
    if path.is_dir():
        files = [p for p in path.rglob("*") if p.is_file() and not p.is_symlink()]
        size = sum(p.stat().st_size for p in files)
        return {
            "name": path.name,
            "file": path.name,
            "kind": "files",
            "preview": f"{len(files)} file{'' if len(files) == 1 else 's'}",
            "size": size,
            "adoptable": bool(_NAME.match(path.name)),
        }
    if not path.is_file():
        return None
    size = path.stat().st_size
    if path.suffix == ".csv":
        with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            head = f.readline().rstrip("\r\n")
            rows = sum(1 for line in f if line.strip())
        cols = [c.strip('"') for c in head.split(",")] if head else []
        return {
            "name": path.stem,
            "file": path.name,
            "kind": "table",
            "preview": f"{rows} row{'' if rows == 1 else 's'}",
            "columns": cols,
            "size": size,
            "adoptable": bool(_NAME.match(path.stem)),
        }
    if size <= step_cli.MAX_OUTPUT_VALUE:
        try:
            text = path.read_text("utf-8").rstrip("\r\n")
        except UnicodeDecodeError:
            text = None
        if text is not None:
            return {
                "name": path.name,
                "file": path.name,
                "kind": "value",
                "preview": text if len(text) <= 80 else text[:80] + "…",
                "size": size,
                "adoptable": bool(_NAME.match(path.name)),
            }
    return {
        "name": path.name,
        "file": path.name,
        "kind": "file",
        "preview": "a file",
        "size": size,
        "adoptable": False,
    }


def take_products(
    changes: StepChanges, out: Path, keep: Path | None, label: str, declared: list[str]
) -> None:
    """What a step gave in `out` (`read_step_outputs`) into `changes`."""
    values, tables, other = read_step_outputs(out, declared, keep, label)
    changes.outputs.update(values)
    changes.tables.update(tables)
    changes.undeclared = other


def stage_gets(
    ctx: Any,
    inputs: dict[str, Any],
    work: Path,
    keep: Path | None,
    sub: str = GETS_FOLDER,
) -> dict[str, dict[str, str]]:
    """Put what a step gets in `work/gets/` (`$CIVEX_IN`), one thing for each name:
    a text or number is the text file `<name>`, structured values the JSON file
    `<name>`, a table the CSV `<name>.csv`, a file (or a set of them) the folder
    `<name>/`. Returns the manifest the step's request carries: `{name: {kind
    (value|json|table|files), path (under the step's folder), value (when small)}}`.
    Tables and files are copied a part at a time."""
    gets = work / sub
    gets.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, str]] = {}
    for name, value in inputs.items():
        if value is None:
            continue
        if not _NAME.match(name):
            raise StepContractError(
                f"input '{name}': a name is letters, digits, '_' and '-'"
            )
        if isinstance(value, dict) and value.get("encoding") in (
            "inline",
            "ndjson_path",
        ):
            from civex.workflows.io_convert import write_table_csv

            write_table_csv(value, gets / f"{name}.csv")
            manifest[name] = {"kind": "table", "path": f"{sub}/{name}.csv"}
            continue
        refs = [value] if _is_file_ref(value) else value
        if isinstance(refs, list) and refs and all(_is_file_ref(r) for r in refs):
            folder = gets / name
            folder.mkdir(exist_ok=True)
            for r in refs:
                ctx.copy_file(r["sha256"], folder / Path(r["filename"]).name)
            manifest[name] = {"kind": "files", "path": f"{sub}/{name}"}
            continue
        if (
            isinstance(value, list)
            and value
            and all(isinstance(r, dict) and set(r) == {"name", "path"} for r in value)
        ):
            folder = gets / name
            folder.mkdir(exist_ok=True)
            for r in value:
                src = Path(r["path"])
                if _is_kept_file(src, keep, work):
                    shutil.copyfile(src, folder / Path(r["name"]).name)
            manifest[name] = {"kind": "files", "path": f"{sub}/{name}"}
            continue
        structured = isinstance(value, (list, dict))
        text = (
            json.dumps(value, default=str)
            if structured
            else str(value).lower()
            if isinstance(value, bool)
            else str(value)
        )
        (gets / name).write_text(text, encoding="utf-8")
        entry = {"kind": "json" if structured else "value", "path": f"{sub}/{name}"}
        if len(text.encode("utf-8")) <= MAX_ENV_VALUE:
            entry["value"] = text
        manifest[name] = entry
    return manifest


def _is_kept_file(src: Path, keep: Path | None, work: Path) -> bool:
    """Whether `src` is a regular file of a set a step gave: inside the run's
    `sets/` folder or the files a Try kept (`trial_cache`), never any other path."""
    from civex.workflows import trial_cache

    if src.is_symlink() or not src.is_file():
        return False
    roots = [(keep or work) / SETS_FOLDER]
    roots.extend(trial_cache.kept_roots())
    resolved = src.resolve()
    return any(r.resolve() in resolved.parents for r in roots)


def stage_item_file(
    item: dict[str, Any], work: Path, keep: Path | None
) -> dict[str, Any]:
    """The `for_each` item as the step is given it: when it is a file of a set
    (its path inside the run's `sets/` folder, never any other path), the file is
    copied to `in/_item/` and the path is that, relative to the step's folder."""
    value = item.get("value")
    if not isinstance(value, dict) or not isinstance(value.get("path"), str):
        return item
    src = Path(value["path"])
    if not _is_kept_file(src, keep, work):
        return item
    dest = work / "in" / "_item"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest / src.name)
    return {**item, "value": {**value, "path": f"in/_item/{src.name}"}}


def _is_file_ref(v: Any) -> bool:
    return isinstance(v, dict) and "sha256" in v and "filename" in v


def _files_not_here(
    ctx: Any, records: list[Any], only_files: list[str] | None
) -> dict[str, str]:
    """The records (id -> why) with a file the step would be given whose bytes
    aren't in this project's store: kept on devices (its field doesn't upload
    to the host) or missing. One missing file is enough to skip the record."""
    has = getattr(ctx, "has_file", None)
    if has is None:
        return {}
    out: dict[str, str] = {}
    for rec in records:
        for name, value in rec.data.items():
            if not _is_file_ref(value) or (only_files and name not in only_files):
                continue
            if not has(value["sha256"]):
                out[str(rec.id)] = (
                    f"{value['filename']} isn't on this computer"
                    if getattr(ctx, "follows_server", False)
                    else f"{value['filename']} is not on the host yet"
                )
                break
    return out


def build_request(
    ctx: Any,
    records: list[Any],
    work: Path,
    *,
    workflow: str,
    step: str,
    params: dict[str, Any],
    inputs: dict[str, Any],
    network: Any = "none",
    resources: dict[str, Any] | None = None,
    only_files: list[str] | None = None,
    extras: dict[str, dict[str, Any]] | None = None,
    out_folder: str = "out",
    workspace: dict[str, Any] | None = None,
    records_file: bool = False,
    find: str | None = None,
    item: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The request for `records`, their files staged under `work/in/<id>/`.
    `records_file`: also `in/_records.jsonl`, one record per line (`$CIVEX_RECORDS`: `id`, `schema`, `fields`, `context`, and `lookup` as paths relative to the folder holding `in/`).
    `find`: the offer of `step_find` for this step, in `context.find`; the
    schemas and the collections the run may write to are staged beside the
    records (`in/_schemas.json`, `in/_collections.json`).
    `workspace` is the workflow's own files
    to check out into the step's working directory (`workflows.workspace`)."""
    out: list[dict[str, Any]] = []
    for rec in records:
        files: dict[str, str] = {}
        for name, value in rec.data.items():
            if not _is_file_ref(value) or (only_files and name not in only_files):
                continue
            rel = Path("in") / str(rec.id) / name / Path(value["filename"]).name
            dest = work / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            ctx.copy_file(value["sha256"], dest)
            files[name] = rel.as_posix()
        out.append(
            {
                "id": str(rec.id),
                "schema": rec.schema_name,
                "fields": rec.data,
                "files": files,
                "context": (extras or {}).get(str(rec.id), {}).get("context", {}),
                "lookup": (extras or {}).get(str(rec.id), {}).get("lookup", {}),
            }
        )
    (work / out_folder).mkdir(parents=True, exist_ok=True)
    if records_file:
        (work / "in").mkdir(parents=True, exist_ok=True)
        with (work / "in").joinpath(step_cli.RECORDS_FILE).open("w") as f:
            for r in out:
                f.write(
                    json.dumps(
                        {
                            k: r[k]
                            for k in ("id", "schema", "fields", "context", "lookup")
                        },
                        default=str,
                    )
                    + "\n"
                )
        _stage_catalog(ctx, work / "in")
    request: dict[str, Any] = {
        "contract": CONTRACT_VERSION,
        "records": out,
        "params": params,
        "inputs": inputs,
        "context": {
            "workflow": workflow,
            "step": step,
            "run_id": getattr(ctx, "job_id", None),
            "trigger": None,
            "root": str(work),
            "out": out_folder,
            "network": network,
            # The workflow's declared `needs.resources` (`cpu`, `memory`,
            # `timeout`, `scratch`; only those it set): the size a host that
            # confines a run applies instead of its default.
            "resources": dict(resources or {}),
            # Where this host keeps the step's cache, so two projects never
            # share one (`Project.cache_scope`); None: the runner's own.
            "cache_scope": getattr(_project_of(ctx), "cache_scope", None),
            # The item of a `for_each` step ({value, index, count}); absent else.
            **({"item": item} if item else {}),
            # False on a host with no project folder: a cache then needs a
            # scope (`cache_scope`) or it is not kept.
            "project_folder": "local_workflows"
            in getattr(_project_of(ctx), "features", {"local_workflows"}),
        },
    }
    if workspace is not None:
        request["workspace"] = workspace
    if find is not None:
        request["context"]["find"] = find
    return request


def _stage_catalog(ctx: Any, folder: Path) -> None:
    """The project's schemas (with their fields, inherited ones included) and
    the collections the run may write to, as `in/_schemas.json` and
    `in/_collections.json` (written once per folder). Skipped for a context that
    has no project behind it."""
    app = getattr(ctx, "_app_ctx", None)
    if app is None or not hasattr(ctx, "list_schemas"):
        return
    schemas_path = folder / step_cli.SCHEMAS_FILE
    if schemas_path.exists():
        return
    all_schemas = ctx.list_schemas()
    names = {s.id: s.name for s in all_schemas}
    schemas = [
        {
            "name": s.name,
            "label": s.label,
            "description": s.description,
            "parent": names.get(s.parent_id),
            "fields": [
                {
                    "name": f.name,
                    "label": f.label,
                    "dtype": f.dtype,
                    "required": f.required,
                    "restrictions": f.restrictions,
                    "default_value": f.default_value,
                }
                for f in ctx.schema_fields(s.name)
            ],
        }
        for s in all_schemas
    ]
    may = app.permissions
    collections = [
        {
            "name": d.name,
            "description": d.description,
            "scope": d.scope,
            "timezone": d.timezone,
        }
        for d in ctx.list_collections()
        if may.can(WRITE_RECORDS, d.id)
    ]
    for path, doc in (
        (schemas_path, schemas),
        (folder / step_cli.COLLECTIONS_FILE, collections),
    ):
        path.write_text(json.dumps(doc, default=str), encoding="utf-8")


def _project_of(ctx: Any) -> Any:
    return getattr(getattr(ctx, "_app_ctx", None), "project", None)


def workspace_of(ctx: Any, spec: Any) -> dict[str, Any] | None:
    """The workflow's own files to check out for a step (see
    `workflows.workspace`); None for any other step, or a context with no
    workflow (a plain preview)."""
    if spec.command is None:
        return None
    files = getattr(ctx, "workspace_files", None)
    folder = getattr(ctx, "workflow_folder", None)
    if files is None or not folder:
        return None
    from civex.workflows.workspace import manifest

    binaries = getattr(ctx, "workspace_binaries", None)
    return manifest(folder, files(), binaries() if binaries else None)


def _groups(
    spec: Any, records: list[Any], contexts: dict[str, dict[str, Any]]
) -> list[list[Any]]:
    """The batch split by `group_by` (in first-seen order); one group when
    there is none."""
    if spec.group_by is None:
        return [records]
    name = spec.group_by.split(".", 1)[1]
    groups: dict[str, list[Any]] = {}
    for r in records:
        key = json.dumps(contexts[str(r.id)].get(name), sort_keys=True, default=str)
        groups.setdefault(key, []).append(r)
    return list(groups.values())


def _propose(
    ctx: Any, *args: Any, **kw: Any
) -> tuple[StepChanges, list[dict[str, Any]]]:
    """`_propose_step`, with the step's offer of live lookups (`step_find`) held
    open around it."""
    with step_find.offered(ctx) as offer:
        return _propose_step(ctx, *args, offer=offer, **kw)


@dataclass
class _Call:
    """What a step is waiting for: the runner's answer to this request."""

    spec: Any
    request: dict[str, Any]
    root: Path
    left: float


def _propose_step(
    ctx: Any, runner: StepRunner, *args: Any, offer: str | None = None, **kw: Any
) -> tuple[StepChanges, list[dict[str, Any]]]:
    """`_propose_step_gen` with its steps run by `runner`, one at a time."""
    gen = _propose_step_gen(ctx, *args, offer=offer, **kw)
    # (in a trial that has written nothing, no transaction is held while a
    # remote step runs: `WorkflowContext.idle_connection`)
    # (a step that may find records live is asking this very session, so
    # the transaction stays open then)
    idle = getattr(ctx, "idle_connection", None)

    def run(call: _Call) -> Any:
        with idle() if idle and offer is None else nullcontext():
            return runner.run(call.spec, call.request, call.root, call.left)

    try:
        first = next(gen)
    except StopIteration as done:
        return done.value  # type: ignore[no-any-return]
    return _drive(gen, first, run)


def _drive(
    gen: Generator[_Call, Any, Any],
    first: _Call | None,
    run: Callable[[_Call], Any],
    answer: Callable[[], Any] | None = None,
) -> Any:
    """Run a `_propose_step_gen` to its end: each request it yields is answered by
    `run(request)` (the first by `answer()` when that is given, a process
    that already ran); a `StepExecutionError` goes back into the generator."""
    assert answer is not None or first is not None
    get = answer or (lambda: run(first))  # type: ignore[arg-type]
    try:
        while True:
            try:
                raw = get()
            except StepExecutionError as e:
                call = gen.throw(e)
            else:
                call = gen.send(raw)
            get = lambda c=call: run(c)  # type: ignore[misc]  # noqa: E731
    except StopIteration as done:
        return done.value


def _propose_step_gen(
    ctx: Any,
    spec: Any,
    records: list[Any],
    root: Path,
    *,
    workflow: str,
    step: str,
    params: dict[str, Any],
    inputs: dict[str, Any],
    network: Any,
    resources: dict[str, Any] | None,
    timeout: float,
    scratch_bytes: int | None,
    offer: str | None = None,
    item: dict[str, Any] | None = None,
) -> Generator[_Call, Any, tuple[StepChanges, list[dict[str, Any]]]]:
    """Everything of `_propose_step` but running the step: stages the records,
    yields a `_Call` for each request, and takes the runner's answer (or the
    `StepExecutionError` it raised) back. So the database work is all in the
    caller's thread and only the running can happen elsewhere."""
    from civex.domain.exceptions import StepTimeoutError
    from civex.workflows.step_context import (
        resolve_context,
        resolve_lookups,
        stage_children,
    )

    # One time budget for the step: every record and every group draws on it.
    deadline = time.monotonic() + timeout
    contexts = resolve_context(ctx, records, spec)
    cache: dict[str, Any] = {}
    total = StepChanges()
    requests: list[dict[str, Any]] = []
    groups = _groups(spec, records, contexts)
    workspace = workspace_of(ctx, spec)
    if item:
        item = stage_item_file(item, root, getattr(ctx, "run_dir", None))
    # What the step gets, as files (`$CIVEX_IN`); its request carries the list.
    inputs = stage_gets(ctx, inputs, root, getattr(ctx, "run_dir", None))
    for n, group in enumerate(groups):
        lookups, skipped = resolve_lookups(ctx, group, contexts, spec, root, cache)
        for rid, why in skipped.items():
            total.resolved[rid] = {"context": contexts[rid], "skipped": why}
            total.log.append(f"skipped {rid[:8]}: {why}")
            total.warnings.append(
                {"level": "warn", "message": f"skipped: {why}", "record": rid}
            )
        kept = [r for r in group if str(r.id) not in skipped]
        # A file whose bytes aren't here (kept on devices, or missing) can't be
        # staged: its record is skipped with a warning and the run goes on.
        absent = _files_not_here(ctx, kept, spec.files)
        for rid, why in absent.items():
            total.resolved[rid] = {"context": contexts[rid], "skipped": why}
            total.log.append(f"skipped {rid[:8]}: {why}")
            total.warnings.append(
                {"level": "warn", "message": f"skipped: {why}", "record": rid}
            )
        kept = [r for r in kept if str(r.id) not in absent]
        if not kept:
            continue
        extras = {
            str(r.id): {"context": contexts[str(r.id)], "lookup": lookups[str(r.id)]}
            for r in kept
        }
        # Each group writes to a folder of its own: two groups can't overwrite
        # each other's outputs.
        out = "out" if len(groups) == 1 else f"out/g{n}"
        request = build_request(
            ctx,
            kept,
            root,
            workflow=workflow,
            step=step,
            params=params,
            inputs=inputs,
            network=network,
            resources=resources,
            only_files=spec.files,
            extras=extras,
            out_folder=out,
            workspace=workspace,
            records_file=True,
            find=offer,
            item=item,
        )
        if spec.children:
            budget = (
                None
                if scratch_bytes is None
                else max(0, scratch_bytes - folder_size(root))
            )
            request["child_ids"] = stage_children(ctx, kept, spec, root, budget)
        _check_scratch(root, scratch_bytes)  # what was staged counts too
        left = deadline - time.monotonic()
        if left <= 0:
            raise StepTimeoutError(
                f"step '{step}' used its {timeout:.0f}s before all its records were done"
            )
        t = time.perf_counter()
        failed: StepExecutionError | None = None
        raw: Any = {}
        try:
            raw = yield _Call(spec, request, root, left)
        except StepExecutionError as e:
            failed = e  # may be the step's own `civex fail`, said below
        _check_scratch(root, scratch_bytes)
        # What the step said with `civex` or plain files in its out folder
        # joins what it answered (a shell step answers only its log).
        # (A job's steps each have a folder of their own: `JobRunner`.)
        try:
            said = parse_response(read_step_out(root / out, request), request)
        except StepContractError:
            if failed is None:
                raise
            said = StepChanges()
        failure = failure_of(said)
        if failure is not None:
            # `civex fail` ends the step with its own message (even if the
            # script went on to exit 0).
            failed = StepExecutionError(failure, kind="step_failed")
        if failed is not None:
            # The notes it and `civex warn` left travel with the error.
            failed.warnings = list(said.warnings)  # type: ignore[attr-defined]
            raise failed
        part = parse_response(raw, request)
        part.absorb(said)
        prefix = out[len("out/") :] + "/" if out != "out" else ""
        if prefix:
            for f in part.files:
                f["path"] = prefix + f["path"]
        total.duration_seconds += time.perf_counter() - t
        total.set.update(part.set)
        total.create += part.create
        total.files += part.files
        total.log += part.log
        total.warnings += part.warnings
        total.outputs.update(part.outputs)
        take_products(
            total,
            root / out,
            getattr(ctx, "run_dir", None),
            f"{step}-{item['index']}" if item else step,
            list(getattr(spec, "outputs", None) or []),
        )
        for r in request["records"]:
            total.resolved[r["id"]] = {"context": r["context"], "lookup": r["lookup"]}
        # What a preview shows of the request: not the script's text, which can
        # be large and is not part of what the step was asked about.
        requests.append(
            {k: v for k, v in request.items() if k not in ("workspace", "child_ids")}
        )
    return total, requests


def _check_scratch(root: Path, limit: int | None) -> None:
    if limit is None:
        return
    used = folder_size(root)
    if used > limit:
        raise StepExecutionError(
            f"the step used {used} bytes of scratch space; "
            f"`needs.resources.scratch` allows {limit}",
            kind="scratch_exceeded",
        )


def preview_step(
    ctx: Any,
    runner: StepRunner,
    spec: Any,
    records: list[Any],
    *,
    workflow: str = "preview",
    step: str = "step",
    params: dict[str, Any] | None = None,
    inputs: dict[str, Any] | None = None,
    network: Any = "none",
    resources: dict[str, Any] | None = None,
    timeout: float = 60.0,
    work: Path | None = None,
    scratch_bytes: int | None = None,
    item: dict[str, Any] | None = None,
) -> tuple[StepChanges, list[dict[str, Any]]]:
    """Run a step on `records` and return what it proposes, committing nothing
    (dry run): the changes (with `resolved`: each record's context and lookups)
    and the requests that were sent, one per `group_by` group. Files the step
    wrote stay under `work` only until the caller is done with it."""
    from civex.workflows.run_folder import new_run_dir

    own = work is None
    root = work or new_run_dir()
    try:
        return _propose(
            ctx,
            runner,
            spec,
            records,
            root,
            workflow=workflow,
            step=step,
            params=params or {},
            inputs=inputs or {},
            network=network,
            resources=resources,
            timeout=timeout,
            scratch_bytes=scratch_bytes,
            item=item,
        )
    finally:
        if own:
            shutil.rmtree(root, ignore_errors=True)


def execute_step(
    ctx: Any,
    runner: StepRunner,
    spec: Any,
    records: list[Any],
    **kw: Any,
) -> StepChanges:
    """Run a step and apply its changes through the run's context (so
    validation, history and triggers all apply), returning them."""
    from civex.workflows.run_folder import new_run_dir

    work = new_run_dir()
    try:
        changes, _ = preview_step(ctx, runner, spec, records, work=work, **kw)
        hold_changes(ctx, changes, work / "out", records, str(kw.get("step") or ""))
        return changes
    finally:
        shutil.rmtree(work, ignore_errors=True)


def execute_items(
    ctx: Any,
    runner: StepRunner,
    spec: Any,
    records: list[Any],
    items: list[Any],
    *,
    parallel: int,
    **kw: Any,
) -> Iterator[tuple[int, StepChanges | Exception]]:
    """`execute_step` once per item of a `for_each`, the steps' processes running
    up to `parallel` at a time. Everything that touches the run's session is
    done here, one item at a time in item order: staging an item before its
    process starts, reading and applying its answer after; a process never gets
    the session. Memory is bounded by `parallel` items in flight, each in its
    own folder that is removed once its changes are applied. Yields `(index,
    changes)`, or `(index, error)` for an item whose step failed."""
    from collections import deque
    from concurrent.futures import Future, ThreadPoolExecutor

    from civex.workflows.run_folder import new_run_dir

    count = len(items)
    window: deque[tuple[int, Path, Any, Future[Any] | None, Any]] = deque()
    pool = ThreadPoolExecutor(max_workers=max(1, parallel))
    nxt = 0
    try:
        while nxt < count or window:
            while nxt < count and len(window) < max(1, parallel):
                root = new_run_dir()
                gen = _propose_step_gen(
                    ctx,
                    spec,
                    records,
                    root,
                    item={"value": items[nxt], "index": nxt, "count": count},
                    **kw,
                )
                try:
                    call = next(gen)
                    future = pool.submit(
                        runner.run, call.spec, call.request, call.root, call.left
                    )
                    window.append((nxt, root, gen, future, None))
                except StopIteration as done:  # nothing to run (all skipped)
                    window.append((nxt, root, gen, None, done.value))
                except (StepExecutionError, StepContractError) as e:
                    window.append((nxt, root, gen, None, e))
                nxt += 1
            n, root, gen, fut, ready = window.popleft()
            outcome: StepChanges | Exception
            try:
                outcome = _finish_item(
                    ctx,
                    runner,
                    gen,
                    fut,
                    ready,
                    root,
                    records,
                    str(kw.get("step") or ""),
                )
            except (StepExecutionError, StepContractError) as e:
                outcome = e
            finally:
                shutil.rmtree(root, ignore_errors=True)
            yield n, outcome
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        for _, root, gen, _, _ in window:
            gen.close()
            shutil.rmtree(root, ignore_errors=True)


def _finish_item(
    ctx: Any,
    runner: StepRunner,
    gen: Any,
    fut: Any,
    ready: Any,
    root: Path,
    records: list[Any],
    step: str = "",
) -> StepChanges:
    """Take an item's process answer back into its staging generator (any
    further requests of a `group_by` step run here, one by one) and apply what
    it proposed."""
    if isinstance(ready, Exception):
        raise ready
    if fut is not None:
        ready = _drive(
            gen,
            None,
            lambda c: runner.run(c.spec, c.request, c.root, c.left),
            fut.result,
        )
    changes, _ = ready
    hold_changes(ctx, changes, root / "out", records, step)
    return changes  # type: ignore[no-any-return]


def summarize_updates(
    changes: StepChanges, records: list[Any]
) -> dict[str, Any] | None:
    """What `changes` do to records, as the editor lists it: how many are updated
    and which fields, how many are made, deleted or given files, and the first
    few changes as `{record, name, field, old, new}`; None when it does none.
    A file is shown as `{file, size}`, any other value as text of at most
    `CHANGE_CHARS`."""
    by_id = {str(r.id): r for r in records}

    def clip(v: Any) -> Any:
        if isinstance(v, dict) and "sha256" in v and "filename" in v:
            return {"file": str(v["filename"]), "size": v.get("size")}
        text = v if isinstance(v, str) else json.dumps(v, default=str)
        return text if len(text) <= CHANGE_CHARS else text[:CHANGE_CHARS] + "…"

    fields: list[str] = []
    preview: list[dict[str, Any]] = []
    for rid, patch in changes.set.items():
        rec = by_id.get(rid)
        for f, v in patch.items():
            if f not in fields:
                fields.append(f)
            if len(preview) < 5:
                preview.append(
                    {
                        "record": rid,
                        "name": getattr(rec, "natural_name", None),
                        "field": f,
                        "old": clip(rec.data.get(f)) if rec is not None else None,
                        "new": clip(v),
                    }
                )
    summary = {
        "records": len(changes.set),
        "fields": fields[:20],
        "kinds": _changes_by_kind(changes, by_id, clip),
        "created": len(changes.create),
        "deleted": len(changes.delete),
        "files": len(changes.files),
        "preview": preview,
    }
    return (
        summary
        if any(summary[k] for k in ("records", "created", "deleted", "files"))
        else None
    )


#: Rows kept per kind for the table of changes (the editor's, a run's page).
KIND_ROWS = 200
#: Characters kept of a value in it.
CHANGE_CHARS = 2_000


def _id_or_none(v: Any) -> str | None:
    return None if v is None or v == "" else str(v)


def _collection_of(rec: Any) -> str | None:
    """The collection a record is in, for leaving its row out for a caller who
    may not read there."""
    return _id_or_none(getattr(rec, "dataset_id", None))


def _changes_by_kind(
    changes: StepChanges, by_id: dict[str, Any], clip: Any
) -> list[dict[str, Any]]:
    """The changes grouped by kind of record, for "Creates 14 Selection records ·
    Updates Status on 1 Recording" and a table per kind: `{kind, created,
    updated, deleted, files, fields, rows}`, a row being `{record, name, op,
    values: {field: {old, new}}}` (at most `KIND_ROWS` a kind)."""
    kinds: dict[str, dict[str, Any]] = {}

    def of(kind: str | None) -> dict[str, Any]:
        k = kind or "record"
        if k not in kinds:
            kinds[k] = {
                "kind": k,
                "created": 0,
                "updated": 0,
                "deleted": 0,
                "files": 0,
                "fields": [],
                "rows": [],
            }
        return kinds[k]

    def row(g: dict[str, Any], r: dict[str, Any]) -> None:
        for f in r["values"]:
            if f not in g["fields"] and len(g["fields"]) < 20:
                g["fields"].append(f)
        if len(g["rows"]) < KIND_ROWS:
            g["rows"].append(r)

    for c in changes.create:
        g = of(c.get("schema"))
        g["created"] += 1
        vals = {
            f: {"old": None, "new": clip(v)} for f, v in (c.get("fields") or {}).items()
        }
        row(
            g,
            {
                "record": None,
                "name": None,
                "op": "create",
                "collection": _id_or_none(c.get("collection")),
                "values": vals,
            },
        )
    for rid, patch in changes.set.items():
        rec = by_id.get(rid)
        g = of(getattr(rec, "schema_name", None))
        g["updated"] += 1
        vals = {
            f: {
                "old": clip(rec.data.get(f))
                if rec is not None and f in rec.data
                else None,
                "new": clip(v),
            }
            for f, v in patch.items()
        }
        name = getattr(rec, "natural_name", None)
        row(
            g,
            {
                "record": rid,
                "name": name,
                "op": "update",
                "collection": _collection_of(rec),
                "values": vals,
            },
        )
    for f in changes.files:
        rid = str(f.get("record"))
        rec = by_id.get(rid)
        g = of(getattr(rec, "schema_name", None))
        g["files"] += 1
        # The file it attaches, by name, on that record's row.
        field = str(f.get("field") or "")
        new = {"file": Path(str(f.get("path") or "")).name}
        mine = next((r for r in g["rows"] if r["record"] == rid), None)
        if mine is None and rec is not None:
            row(
                g,
                {
                    "record": rid,
                    "name": rec.natural_name,
                    "op": "update",
                    "collection": _collection_of(rec),
                    "values": {},
                },
            )
            mine = (
                g["rows"][-1] if g["rows"] and g["rows"][-1]["record"] == rid else None
            )
        if mine is not None and field:
            mine["values"][field] = {
                "old": clip(rec.data.get(field)) if rec is not None else None,
                "new": new,
            }
            if field not in g["fields"] and len(g["fields"]) < 20:
                g["fields"].append(field)
    for rid in changes.delete:
        rec = by_id.get(rid)
        g = of(getattr(rec, "schema_name", None))
        g["deleted"] += 1
        name = getattr(rec, "natural_name", None)
        row(
            g,
            {
                "record": rid,
                "name": name,
                "op": "delete",
                "collection": _collection_of(rec),
                "values": {},
            },
        )
    return list(kinds.values())


@dataclass
class Proposal:
    """What a step would change, ready for the workflow's Apply step
    (`workflows.pending`): files already stored, so `set` and the created
    records' fields hold their file references. Nothing is written by making one."""

    step: str
    set: dict[str, dict[str, Any]]
    create: list[dict[str, Any]]
    delete: list[str]
    anchor: dict[str, str | None]  # given record id -> its collection
    updates: dict[str, Any] | None = None


def propose_changes(
    ctx: Any, changes: StepChanges, out_dir: Path, records: list[Any], step: str = ""
) -> Proposal:
    """`changes` checked as the step that made them and made ready to apply:
    what it would delete is allowed, its files are regular files under its out
    folder and are stored now (the folder goes when the step ends). The records
    themselves are not touched: `apply_proposal` does that."""
    changes.updates = summarize_updates(changes, records)
    if changes.delete and not _may_delete(ctx):
        raise StepContractError(
            "the step deleted records, but the workflow's `needs.capabilities` "
            "doesn't allow it: add 'delete' (or 'delete_record')"
        )
    patches: dict[str, dict[str, Any]] = {
        rid: dict(f) for rid, f in changes.set.items()
    }
    for f in changes.files:
        path = out_dir / f["path"]
        if not is_safe_output(out_dir, f["path"]):
            raise StepContractError(
                f"the step named output file '{f['path']}' but didn't write a "
                "regular file there (links and paths outside out/ are refused)"
            )
        name = f.get("filename") or path.name
        ref = ctx.store_path(path, name)
        patches.setdefault(f["record"], {})[f["field"]] = ref.to_dict()
    creates = []
    for c in changes.create:
        c = dict(c)
        if c.get("ref") is not None:
            c["fields"] = {
                **(c.get("fields") or {}),
                **patches.pop("@" + str(c["ref"]), {}),
            }
        creates.append(c)
    return Proposal(
        step=step,
        set=patches,
        create=creates,
        delete=list(changes.delete),
        anchor={str(r.id): getattr(r, "dataset_name", None) for r in records},
        updates=changes.updates,
    )


def apply_proposal(ctx: Any, proposal: Proposal) -> None:
    """Write what `proposal` holds through the run's context (validation,
    history, triggers): fields, then new records, then deletes. A refusal
    names the step that proposed the change."""
    try:
        _apply_proposal(ctx, proposal)
    except Exception as e:
        if not proposal.step:
            raise
        raise StepContractError(
            f"what step '{proposal.step}' changed was refused: {e}"
        ) from e


def _apply_proposal(ctx: Any, proposal: Proposal) -> None:
    """Each change on its own: one the workflow's `may_change` refuses
    (`NotInMayChange`, noted by the gate) is left out and the rest still save;
    a record made under a refused one is refused with it."""
    from civex.workflows.may_change import NotInMayChange

    ctx.saving_step = proposal.step or None
    gate = getattr(ctx, "gate", None)
    if gate is not None:
        gate.by_proposal = True
    try:
        may_delete = getattr(ctx, "may_delete", lambda rid: True)
        going = {rid for rid in proposal.delete if may_delete(rid)}
        for rid, fields in proposal.set.items():
            if rid in going:  # no use setting what is about to go
                continue
            ctx.patch_record(rid, fields)
        made: dict[str, str | None] = {}  # `@ref` -> the id made (None: refused)
        for c in proposal.create:
            dataset = c.get("collection")
            parent = c.get("parent")
            if parent and parent.startswith("@"):
                parent = made.get(parent)
                if parent is None:
                    if c.get("ref") is not None:
                        made["@" + str(c["ref"])] = None
                    continue  # its parent was not saved
            if dataset is None:
                if parent in proposal.anchor:
                    dataset = proposal.anchor[parent]
                elif parent:
                    found = ctx.get_record(parent)
                    dataset = found.dataset_name if found else None
                else:
                    dataset = next(iter(proposal.anchor.values()), None)
                dataset = dataset or (ctx.dataset.name if ctx.dataset else None)
            if dataset is None:
                raise StepContractError("'create' needs a 'collection' here")
            try:
                rec = ctx.create_record(
                    dataset, c["schema"], c.get("fields", {}), parent
                )
            except NotInMayChange:
                rec = None
            if c.get("ref") is not None:
                made["@" + str(c["ref"])] = str(rec.id) if rec is not None else None
        for rid in proposal.delete:
            try:
                ctx.delete_record(rid)
            except NotInMayChange:
                pass
    finally:
        ctx.saving_step = None
        if gate is not None:
            gate.by_proposal = False


def hold_changes(
    ctx: Any, changes: StepChanges, out_dir: Path, records: list[Any], step: str = ""
) -> None:
    """A step's changes, checked and kept for the run's Apply step (applied at
    once where there is no run to hold them)."""
    pending = getattr(ctx, "pending", None)
    if pending is None:
        apply_changes(ctx, changes, out_dir, records)
    else:
        pending.add(propose_changes(ctx, changes, out_dir, records, step))


def apply_changes(
    ctx: Any, changes: StepChanges, out_dir: Path, records: list[Any]
) -> None:
    """`propose_changes` and `apply_proposal` at once (a step outside a run)."""
    apply_proposal(ctx, propose_changes(ctx, changes, out_dir, records))


def _may_delete(ctx: Any) -> bool:
    """Whether the workflow's `needs.capabilities` lets its steps delete: not
    declared, or granting `delete_record` (`delete` does). What may be deleted
    is the workflow's `may_change`, checked as the run saves."""
    from civex.workflows.host_api import granted

    caps = getattr(ctx, "capabilities", None)
    return caps is None or "delete_record" in granted(caps)
