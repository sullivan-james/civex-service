#!/usr/bin/env python3
"""The `civex` command a shell step runs, and the format of what it writes.

Standard library only and one file: a host stages this very file as `civex` on
the step's PATH (`workflows.step_sdk.sdk_files`), and civex itself imports it to
read what a step wrote, so the format is defined once, here.

A step is told where things are by environment variables:

- ``CIVEX_RECORDS``: path of ``records.jsonl``, one record per line
  (``{"id", "schema", "parent", "fields"}``; ``parent`` is the id of the record
  it sits inside, or null) as they were when the job began.
- ``CIVEX_RECORD_ID`` (set when the step has exactly one record) and
  ``CIVEX_RECORD_COUNT``.
- ``CIVEX_INPUT_DIR``: the staged files, ``<id>/<field>/<filename>``.
- ``CIVEX_OUT``: a folder of this step's own. What the step leaves there is
  its answer. ``CIVEX_PRIOR_OUT``: the folders of the job's earlier steps
  (separated by the path separator: ``:``, ``;`` on Windows; oldest first), whose changes the commands below show.

- ``CIVEX_SCHEMAS``: the project's schemas with their fields, as one JSON list
  (``civex schemas``, ``civex schemas get NAME``); ``CIVEX_COLLECTIONS``: the
  collections the run may write to (``civex collections``). Both staged by the
  host when the step starts, read-only.
- ``CIVEX_SOCKET`` (only when the workflow's ``needs.capabilities`` lists
  ``find_records`` or ``read``): a unix socket the host serves for this step,
  for the live reads below (``records find``; ``records get`` and ``file get``
  of a record that is not one of the step's own).

The commands read the files above and append to ``$CIVEX_OUT/changes.json``
and ``$CIVEX_OUT/files/``. Nothing is written to the project by the step: what
it leaves is what it would change, and the run saves it when it ends,
through civex (validation, history, triggers) as the workflow's own
account. Only the live reads talk to anything, and only to that socket. The
answer is made of:

- ``changes.json``: the changes, one JSON object per line (or one JSON list of
  them), in order:

  - ``{"op": "update", "record": id, "set": {field: value}, "unset": [field]}``
  - ``{"op": "create", "kind": k, "fields": {..}, "collection": c, "parent":
    id | "@ref", "ref": "name"}``: other lines name the new record ``"@name"``
    (it has no id yet); a ``parent`` must be created before its children.
  - ``{"op": "attach", "record": id | "@ref", "field": f, "path": p,
    "filename": n}``: the file at ``p`` (in ``$CIVEX_OUT``) goes in that field.
  - ``{"op": "delete", "record": id}``: a record of the step, removed when the
    workflow's ``needs.capabilities`` lists ``delete_record`` or ``delete``.
  - ``{"op": "warn" | "fail", "message": m, "record": id | null}`` (below) and
    ``{"op": "log", "message": m}``: notes on the run, never held for Apply.

  A step may name only the records it was given, and the ones it creates by
  their ``@ref``. A later ``set`` of a field wins. (``civex log`` only writes to
  stderr, which is the step's log.)
- ``set.json``: ``{id: {field: value}}``, before the lines.
- ``<record id>/<field>.<ext>``: the file is attached to that field of that
  record (the filename is the file's own). A top-level file or a folder that is
  not a record id is the step's scratch space and is ignored.
- ``files/``: where ``civex file put`` keeps what it attaches.

``civex warn "message" [--record ID]`` leaves a warning: the step goes on, and
the run, when it ends, is "completed with warnings" with the message (on the
step, and next to the record when one is named). ``civex fail "message"
[--record ID]`` leaves a failure and exits 1: the step stops (the script, under
``bash -e``) and the run fails with that message instead of "exited with 1".
Both only write to ``changes.json``, so they work the same on a remote runner:
what comes back is the step's out folder. A warning or failure never holds back
or undoes the record change that started the run; it is a note on the run.

Artifacts are files the job keeps for people (a report, a build), not changes
to records. ``CIVEX_ARTIFACTS`` is the job's folder for them: ``civex artifact
upload NAME PATH...`` copies files there, and a plain ``$CIVEX_ARTIFACTS/NAME/...``
folder is the same thing. ``civex artifact get NAME [DEST]`` copies one back,
from this job or (``CIVEX_ARTIFACTS_IN``) from an earlier job of the same run.
The host keeps each artifact as ``NAME/manifest.json`` (`artifact_manifest`) and
``NAME/files/...``.

A step after another sees the earlier step's ``set`` and attached files in
``civex records`` and ``civex file get`` (they read ``CIVEX_PRIOR_OUT`` too);
``CIVEX_RECORDS`` itself is the file as the job began (a record an earlier step
deleted is left out of ``civex records``). Records a step creates have no id
yet, so a later step does not see them.

``civex records find SCHEMA [--where field=value ...] [--limit N] [--fields a,b]``
reads the project's records live, as the workflow's account may read them (any
collection), one JSON line each, in the shape of ``$CIVEX_RECORDS`` lines
(``{"id", "schema", "parent", "fields"}``, plus ``collection``). It sees the
stored records, not changes this job has not applied yet. ``civex records get
ID`` reads a record that is not one of the step's own the same way (``--parent``:
the record's parent instead), and ``civex file get ID FIELD`` fetches the file
of such a record to the step's temporary folder (or ``--to``), a chunk at a
time, at most ``MAX_FILE_BYTES``. The records are those the workflow's account
may read; one it may not read is answered as if it did not exist.

The protocol on the socket is one request per connection, one line of JSON
each way (``FIND_VERSION``; an op a host doesn't know is refused, so ops are
added without a new version)::

    {"v": 1, "op": "find", "schema": s, "where": ["f=v"], "fields": [..] | null,
     "limit": n, "cursor": c | null}
 -> {"v": 1, "ok": true, "count": k, "next": c | null}   (after k record lines)
    {"v": 1, "op": "get", "ids": [id, ..], "fields": [..] | null}
 -> {"v": 1, "ok": true, "count": k, "next": null}      (after k record lines)
    {"v": 1, "op": "file", "record": id, "field": f, "offset": o, "length": n,
     "sha256": s | null}
 -> {"v": 1, "ok": true, "size": z, "sha256": s, "filename": name, "offset": o,
     "length": k}                          (then exactly k bytes of the file)
 -> {"v": 1, "ok": false, "error": "..."}

The server answers ``count`` record lines then a trailer line, so a page is
never one large document; a page holds at most ``MAX_PAGE`` records and
``MAX_RESPONSE_BYTES`` bytes, and the command asks for the next page with the
trailer's ``next`` until it has ``--limit`` records (default 1000). A file comes
in pieces of at most ``FILE_CHUNK`` bytes, each its own request (``length`` 0
asks only for the header); ``sha256`` names the content the first piece had, so
a file that changes between pieces is refused rather than mixed. Every answer
fits in one buffer of a relay, which is how a host with remote runners carries
it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

CHANGES = "changes.json"
SET_FILE = "set.json"
FILES_DIR = "files"
RECORDS_FILE = "_records.jsonl"  # where a host stages CIVEX_RECORDS, under in/
SCHEMAS_FILE = "_schemas.json"  # where a host stages CIVEX_SCHEMAS, under in/
COLLECTIONS_FILE = "_collections.json"  # where a host stages CIVEX_COLLECTIONS
ARTIFACTS_IN = "_artifacts"  # where a host stages earlier artifacts, under in/
ARTIFACT_MANIFEST = "manifest.json"  # in a kept artifact's folder
ARTIFACT_FILES = "files"  # in a kept artifact's folder

MAX_CHANGES_BYTES = 64 * 1024 * 1024  # of changes.json a step may leave
MAX_LINE_BYTES = 8 * 1024 * 1024  # of one line
MAX_OUTPUT_VALUE = 64 * 1024  # of one `output`
MAX_DELETES = 100_000  # record ids a step may name for deletion
FIND_VERSION = 1  # of the protocol on $CIVEX_SOCKET
MAX_REQUEST_BYTES = 64 * 1024  # of one request line
MAX_RESPONSE_BYTES = 8 * 1024 * 1024  # of one page, all its lines
MAX_RESPONSE_LINE = 4 * 1024 * 1024  # of one line (a record)
MAX_PAGE = 500  # records in one page
DEFAULT_FIND_LIMIT = 1000
FILE_CHUNK = 4 * 1024 * 1024  # of a file, in one answer
MAX_FILE_BYTES = 2 * 1024**3  # of a file a step may fetch
FETCHED_DIR = "civex-files"  # under the step's temporary folder
#: Names an `output` may not take: the keys a step's outcome already has.
RESERVED_OUTPUTS = frozenset(
    {
        "records_set",
        "records_created",
        "records_deleted",
        "files",
        "log",
        "resolved",
        "ok",
        "error",
        "warnings",
    }
    | {"exit_code"}
)
_OUTPUT_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_OPS = ("update", "create", "attach", "delete", "warn", "fail", "log")
_OP_KEYS = {
    "update": {"record", "set", "unset"},
    "create": {"kind", "fields", "collection", "parent", "ref"},
    "attach": {"record", "field", "path", "filename"},
    "delete": {"record"},
    "warn": {"message", "record"},
    "fail": {"message", "record"},
    "log": {"message"},
}
_REF = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")
MAX_NOTES = 1000  # warnings (and failures) one step may leave
MAX_NOTE_CHARS = 2000  # of one message
_RECORD_ID = re.compile(r"^[0-9a-fA-F-]{32,36}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ARTIFACT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class ChangesError(ValueError):
    """What a step left in its output folder isn't valid."""


# -- reading what a step wrote (host and CLI share this) ---------------------------------


def empty_answer() -> dict[str, Any]:
    return {
        "set": {},
        "create": [],
        "files": [],
        "log": [],
        "delete": [],
        "warn": [],
        "fail": [],
    }


def note(message: Any, record: Any = None) -> dict[str, Any]:
    """One warning or failure as written: `{"message", "record"}` (record null
    when it is about the step, not a record)."""
    if not isinstance(message, str) or not message.strip():
        raise ChangesError("a warning or failure needs a message")
    if record is not None and (not isinstance(record, str) or not record):
        raise ChangesError("a note's 'record' must be a record id")
    return {"message": message.strip()[:MAX_NOTE_CHARS], "record": record or None}


def _notes(part: dict[str, Any], key: str) -> list[dict[str, Any]]:
    items = part.get(key) or []
    if not isinstance(items, list):
        raise ChangesError(f"'{key}' must be a list")
    out = []
    for item in items:
        if isinstance(item, str):
            item = {"message": item}
        if not isinstance(item, dict):
            raise ChangesError(f"'{key}' holds {{message, record}} objects")
        out.append(note(item.get("message"), item.get("record")))
    return out


def merge(into: dict[str, Any], part: dict[str, Any]) -> None:
    """Fold one change (or a whole answer) into `into`, in order."""
    for rid, fields in (part.get("set") or {}).items():
        if not isinstance(fields, dict):
            raise ChangesError(f"'set' for record {rid} must be an object")
        into["set"].setdefault(rid, {}).update(fields)
    for c in part.get("create") or []:
        ref = c.get("ref") if isinstance(c, dict) else None
        if ref is not None and any(x.get("ref") == ref for x in into["create"]):
            raise ChangesError(f"two records are created as '@{ref}'")
        into["create"].append(c)
    into["files"] += list(part.get("files") or [])
    into["log"] += [str(x) for x in (part.get("log") or [])]
    for key in ("warn", "fail"):
        into[key] += _notes(part, key)
        if len(into[key]) > MAX_NOTES:
            raise ChangesError(f"a step may leave at most {MAX_NOTES} {key} notes")
    ids = part.get("delete") or []
    if not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids):
        raise ChangesError("'delete' must be a list of record ids")
    seen = set(into["delete"])
    into["delete"] += [i for i in dict.fromkeys(ids) if i not in seen]
    if len(into["delete"]) > MAX_DELETES:
        raise ChangesError(f"'delete' names over {MAX_DELETES} records")


def _ops(path: Path) -> Iterator[tuple[int, Any]]:
    """The lines of ``changes.json`` (or the items of the one list it holds)."""
    with path.open("rb") as f:
        head = f.read(64).lstrip()
        f.seek(0)
        if head.startswith(b"["):
            try:
                items = json.loads(f.read().decode("utf-8", "replace"))
            except json.JSONDecodeError as e:
                raise ChangesError(f"{CHANGES} isn't JSON: {e}") from e
            if not isinstance(items, list):
                raise ChangesError(f"{CHANGES} must be a list of changes")
            yield from enumerate(items, 1)
            return
        for n, raw in enumerate(f, 1):
            if len(raw) > MAX_LINE_BYTES:
                raise ChangesError(f"{CHANGES} line {n} is over {MAX_LINE_BYTES} bytes")
            text = raw.decode("utf-8", "replace").strip()
            if not text:
                continue
            try:
                yield n, json.loads(text)
            except json.JSONDecodeError as e:
                raise ChangesError(f"{CHANGES} line {n} isn't JSON: {e}") from e


def _target(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value or value == "@":
        raise ChangesError(f"'{what}' must be a record id (or '@ref')")
    return value


def part_of(op: Any) -> dict[str, Any]:
    """One change as written in ``changes.json``, as a piece of the answer."""
    if not isinstance(op, dict):
        raise ChangesError("a change must be a JSON object")
    kind = op.get("op")
    if kind not in _OPS:
        raise ChangesError(f"'op' must be one of {', '.join(_OPS)}")
    unknown = set(op) - _OP_KEYS[kind] - {"op"}
    if unknown:
        raise ChangesError(f"a '{kind}' has unknown keys: {sorted(unknown)}")
    if kind == "update":
        rid = _target(op.get("record"), "record")
        fields = op.get("set") or {}
        unset = op.get("unset") or []
        if not isinstance(fields, dict):
            raise ChangesError("'set' must map fields to values")
        if not isinstance(unset, list) or not all(isinstance(f, str) for f in unset):
            raise ChangesError("'unset' must be a list of fields")
        return {"set": {rid: {**fields, **dict.fromkeys(unset)}}}
    if kind == "create":
        if not isinstance(op.get("kind"), str) or not op["kind"]:
            raise ChangesError("a 'create' needs a 'kind'")
        change: dict[str, Any] = {
            "schema": op["kind"],
            "fields": op.get("fields") or {},
        }
        if not isinstance(change["fields"], dict):
            raise ChangesError("a 'create''s fields must be an object")
        for key in ("collection", "parent"):
            if op.get(key) is not None:
                if not isinstance(op[key], str) or not op[key]:
                    raise ChangesError(f"'{key}' must be a name or id")
                change[key] = op[key]
        ref = op.get("ref")
        if ref is not None:
            if not isinstance(ref, str) or not _REF.match(ref.lstrip("@")):
                raise ChangesError(
                    f"'ref' {ref!r} isn't a name (letters, digits, _ . -)"
                )
            change["ref"] = ref.lstrip("@")
        return {"create": [change]}
    if kind == "attach":
        if not isinstance(op.get("field"), str) or not isinstance(op.get("path"), str):
            raise ChangesError("an 'attach' needs 'field' and 'path'")
        f = {
            "record": _target(op.get("record"), "record"),
            "field": op["field"],
            "path": op["path"],
        }
        if op.get("filename") is not None:
            f["filename"] = str(op["filename"])
        return {"files": [f]}
    if kind == "delete":
        return {"delete": [_target(op.get("record"), "record")]}
    if kind == "log":
        return {"log": [str(op.get("message", ""))]}
    return {kind: [{"message": op.get("message"), "record": op.get("record")}]}


def _lines(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    old = path.with_name("changes.jsonl")
    if old.is_file() and not old.is_symlink():
        raise ChangesError(
            f"the step left changes.jsonl: it is now {CHANGES}, one "
            '{"op": ...} change per line'
        )
    if path.is_symlink() or not path.is_file():
        return
    if path.stat().st_size > MAX_CHANGES_BYTES:
        raise ChangesError(
            f"{CHANGES} is {path.stat().st_size} bytes: the most is {MAX_CHANGES_BYTES}"
        )
    for n, op in _ops(path):
        try:
            yield n, part_of(op)
        except ChangesError as e:
            raise ChangesError(f"{CHANGES} line {n}: {e}") from e


def read_out(out: Path, given: set[str] | None = None) -> dict[str, Any]:
    """Everything a step left in `out`, as one answer of the step contract
    Paths in `files` are relative to `out`. `given`: the record
    ids a folder may be named for (None: any folder that isn't `files/`)."""
    answer = empty_answer()
    if not out.is_dir():
        return answer
    sets = out / SET_FILE
    if sets.is_file() and not sets.is_symlink():
        if sets.stat().st_size > MAX_CHANGES_BYTES:
            raise ChangesError(f"{SET_FILE} is over {MAX_CHANGES_BYTES} bytes")
        try:
            doc = json.loads(sets.read_text("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise ChangesError(f"{SET_FILE} isn't JSON: {e}") from e
        if not isinstance(doc, dict):
            raise ChangesError(f"{SET_FILE} must map record ids to fields")
        merge(answer, {"set": doc})
    for child in sorted(out.iterdir()):
        if (
            child.name in (FILES_DIR,)
            or child.is_symlink()
            or not child.is_dir()
            or (given is not None and child.name not in given)
            # (a folder of the step's own outputs is not a record's)
            or (given is None and not _RECORD_ID.match(child.name))
        ):
            continue
        for f in sorted(child.iterdir()):
            if f.is_symlink() or not f.is_file():
                continue
            answer["files"].append(
                {
                    "record": child.name,
                    "field": f.name.split(".", 1)[0],
                    "path": f"{child.name}/{f.name}",
                    "filename": f.name,
                }
            )
    for n, change in _lines(out / CHANGES):
        try:
            merge(answer, change)
        except ChangesError as e:
            raise ChangesError(f"{CHANGES} line {n}: {e}") from e
    return answer


# -- artifacts (host and CLI share this) -------------------------------------------------


def valid_artifact_name(name: Any) -> bool:
    """Letters, digits, `.`, `_` and `-`, starting with a letter or digit, at most 100."""
    return (
        isinstance(name, str)
        and bool(_ARTIFACT_NAME.match(name))
        and not name.endswith(".")
    )


def artifact_files(folder: Path) -> Iterator[Path]:
    """The regular files under `folder`, sorted, links and special files left out."""
    if folder.is_symlink() or not folder.is_dir():
        return
    for base, dirs, names in os.walk(folder, followlinks=False):
        dirs.sort()
        for n in sorted(names):
            path = Path(base) / n
            if path.is_file() and not path.is_symlink():
                yield path


def file_sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def artifact_manifest(name: str, folder: Path) -> dict[str, Any]:
    """The manifest of the artifact whose files are under `folder`:
    ``{"name", "size", "files": [{"path", "size", "sha256"}]}`` (paths relative
    to `folder`, ``/``-separated, sorted)."""
    files = [
        {
            "path": p.relative_to(folder).as_posix(),
            "size": p.stat().st_size,
            "sha256": file_sha256(p),
        }
        for p in artifact_files(folder)
    ]
    return {"name": name, "size": sum(f["size"] for f in files), "files": files}


# -- the commands ---------------------------------------------------------------------------


class _Fail(Exception):
    pass


class _Exit(Exception):
    """End the command with this exit code, nothing more to say."""

    def __init__(self, code: int) -> None:
        self.code = code


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise _Fail(
            f"{name} isn't set: `civex` here runs inside a workflow's command step"
        )
    return value


def _out() -> Path:
    out = Path(_env("CIVEX_OUT"))
    out.mkdir(parents=True, exist_ok=True)
    return out


def _dirs() -> list[Path]:
    """The folders whose changes show: earlier steps' (oldest first), then this one's."""
    prior = [
        Path(p) for p in os.environ.get("CIVEX_PRIOR_OUT", "").split(os.pathsep) if p
    ]
    return [*prior, Path(_env("CIVEX_OUT"))]


def _pending() -> dict[str, Any]:
    answer = empty_answer()
    files: dict[tuple[str, str], str] = {}
    for d in _dirs():
        part = read_out(d)
        merge(
            answer,
            {"set": part["set"], "delete": part["delete"]},
        )
        for f in part["files"]:
            files[(f["record"], f["field"])] = str(d / f["path"])
    answer["_files"] = files
    return answer


def _records() -> Iterator[dict[str, Any]]:
    path = Path(_env("CIVEX_RECORDS"))
    if not path.is_file():
        return
    with path.open("rb") as f:
        for raw in f:
            if raw.strip():
                yield json.loads(raw)


def _seen(pending: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The records as the job began with earlier changes laid over them."""
    sets = pending["set"]
    gone = set(pending["delete"])
    attached: dict[str, dict[str, str]] = {}
    for (rid, field), path in pending["_files"].items():
        attached.setdefault(rid, {})[field] = path
    for rec in _records():
        if rec["id"] in gone:
            continue
        fields = {**rec["fields"], **sets.get(rec["id"], {})}
        for field, path in attached.get(rec["id"], {}).items():
            fields[field] = {"filename": Path(path).name, "pending": True}
        yield {**rec, "fields": fields}


def _known(rid: str) -> None:
    if not any(r["id"] == rid for r in _records()):
        raise _Fail(f"no record {rid} in this step's records")


def _append(change: dict[str, Any]) -> None:
    path = _out() / CHANGES
    if path.is_file():
        with path.open("rb") as f:
            if f.read(64).lstrip().startswith(b"["):
                raise _Fail(
                    f"{CHANGES} holds a JSON list: write the change into it, "
                    "or write one change per line"
                )
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(change, separators=(",", ":"), default=str) + "\n")


def _pairs(items: list[str]) -> dict[str, Any]:
    """`field=text`, `field:=<json>`, `field@=<file whose text is the value>`."""
    fields: dict[str, Any] = {}
    for item in items:
        m = re.match(r"^([^=:@]+)(:=|@=|=)(.*)$", item, re.S)
        if not m:
            raise _Fail(f"'{item}' isn't field=value (or field:=json, field@=file)")
        name, op, value = m.groups()
        if op == ":=":
            try:
                fields[name] = json.loads(value)
            except json.JSONDecodeError as e:
                raise _Fail(f"{name}:= needs JSON: {e}") from e
        elif op == "@=":
            try:
                fields[name] = Path(value).read_text("utf-8")
            except (OSError, UnicodeDecodeError) as e:
                raise _Fail(f"{name}@= can't read {value}: {e}") from e
        else:
            fields[name] = value
    return fields


def _cmd_records(a: argparse.Namespace) -> None:
    if a.action == "list":
        for rec in _seen(_pending()):
            if a.schema and rec["schema"] != a.schema:
                continue
            print(rec["id"] if a.ids else json.dumps(rec, default=str))
    elif a.action == "get":
        rec = _record(a.id)
        if a.parent:
            if not rec.get("parent"):
                raise _Fail(f"record {a.id} has no parent")
            rec = _record(str(rec["parent"]))
        if a.field:
            value = rec["fields"].get(a.field)
            print(value if isinstance(value, str) else json.dumps(value))
        else:
            print(json.dumps(rec, default=str))
    elif a.action == "set":
        _known(a.id)
        _append({"op": "update", "record": a.id, "set": _pairs(a.pairs)})
    elif a.action == "find":
        _find(a)
    elif a.action == "delete":
        for rid in a.ids:
            _known(rid)
        for rid in dict.fromkeys(a.ids):
            _append({"op": "delete", "record": rid})
    elif a.action == "create":
        change: dict[str, Any] = {
            "op": "create",
            "kind": a.schema,
            "fields": _pairs(a.pairs),
        }
        if a.collection:
            change["collection"] = a.collection
        if a.parent:
            _known(a.parent)
            change["parent"] = a.parent
        _append(change)


def _socket(what: str) -> str:
    """The host's socket for live reads, or a failure saying what it needs."""
    path = os.environ.get("CIVEX_SOCKET")
    if not path:
        raise _Fail(
            f"CIVEX_SOCKET isn't set: {what} reads the project live, which "
            "needs the workflow's `needs.capabilities` to list 'find_records' "
            "(or 'read')"
        )
    return path


def _record_id(rid: str) -> str:
    if not _RECORD_ID.match(rid):
        raise _Fail(f"'{rid}' isn't a record id")
    return rid


def _record(rid: str) -> dict[str, Any]:
    """Record `rid`: one of the step's own (with earlier changes), else read
    live through the host's socket."""
    for rec in _seen(_pending()):
        if rec["id"] == rid:
            return rec
    if not os.environ.get("CIVEX_SOCKET"):
        raise _Fail(
            f"no record {rid} in this step's records (reading any other record "
            "needs the workflow's `needs.capabilities` to list 'find_records' "
            "or 'read')"
        )
    _record_id(rid)
    lines: list[bytes] = []
    request = {"v": FIND_VERSION, "op": "get", "ids": [rid], "fields": None}
    _ask(_socket("`records get`"), request, lines.append)
    for raw in lines:  # asked for one id: the one line is it (in civex's own spelling)
        rec = json.loads(raw)
        if isinstance(rec, dict) and rec.get("id"):
            return rec
    raise _Fail(f"no record {rid} (or the workflow's account can't read it)")


def _find(a: argparse.Namespace) -> None:
    """`records find`: pages of records from the socket the host serves."""
    path = _socket("`records find`")
    if a.limit < 1:
        raise _Fail("--limit must be at least 1")
    fields = [f for f in (a.fields or "").split(",") if f] or None
    # `--where` is civex's own field=value (the same as `civex record find`).
    for item in a.where or []:
        if "=" not in item:
            raise _Fail(f"'{item}' isn't field=value")
    left, cursor = a.limit, None
    while left > 0:
        request = {
            "v": FIND_VERSION,
            "op": "find",
            "schema": a.schema,
            "where": list(a.where or []),
            "fields": fields,
            "limit": min(left, MAX_PAGE),
            "cursor": cursor,
        }
        count, cursor = _ask(path, request, _print_line)
        left -= count
        if cursor is None or count == 0:
            return


def _print_line(raw: bytes) -> None:
    sys.stdout.write(raw.decode("utf-8", "replace").rstrip("\n") + "\n")


def _connect(path: str, request: dict[str, Any]) -> socket.socket:
    line = json.dumps(request, separators=(",", ":")).encode() + b"\n"
    if len(line) > MAX_REQUEST_BYTES:
        raise _Fail(f"the request is over {MAX_REQUEST_BYTES} bytes")
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    except (AttributeError, OSError) as e:
        raise _Fail(f"unix sockets aren't available here: {e}") from e
    sock.settimeout(120)
    try:
        sock.connect(path)
        sock.sendall(line)
    except (OSError, TimeoutError) as e:
        sock.close()
        raise _Fail(f"can't reach the host's socket ({path}): {e}") from e
    return sock


def _refused(trailer: dict[str, Any], op: str) -> None:
    """Fail with the host's refusal (an older host doesn't know newer ops)."""
    if trailer.get("ok"):
        if trailer.get("v") != FIND_VERSION:
            raise _Fail(
                f"the host speaks protocol {trailer.get('v')}, not {FIND_VERSION}"
            )
        return
    error = str(trailer.get("error") or "the host refused the request")
    if error.startswith("unknown request"):
        error = f"this host can't answer '{op}' yet (it runs an older civex)"
    raise _Fail(error)


def _ask(path: str, request: dict[str, Any], emit: Any) -> tuple[int, str | None]:
    """One request on the socket: each record line it answers is given to
    `emit` as it arrives; returns how many there were and the next page's
    cursor."""
    sock = _connect(path, request)
    count, total = 0, 0
    trailer: dict[str, Any] = {}
    try:
        with sock.makefile("rb") as f:
            while True:
                raw = f.readline(MAX_RESPONSE_LINE + 1)
                total += len(raw)
                if not raw:
                    raise _Fail("the host's answer ended before its last line")
                if len(raw) > MAX_RESPONSE_LINE or total > MAX_RESPONSE_BYTES + 1024:
                    raise _Fail("the host's answer is larger than the most allowed")
                try:
                    last = json.loads(raw)
                except json.JSONDecodeError:
                    raise _Fail("the host's answer isn't JSON lines") from None
                if isinstance(last, dict) and "ok" in last and "id" not in last:
                    trailer = last
                    break
                emit(raw)
                count += 1
    except (OSError, TimeoutError) as e:
        raise _Fail(f"can't reach the host's socket ({path}): {e}") from e
    finally:
        sock.close()
    _refused(trailer, str(request.get("op")))
    nxt = trailer.get("next")
    return count, nxt if isinstance(nxt, str) else None


def _staged(env: str) -> list[dict[str, Any]]:
    path = Path(_env(env))
    try:
        doc = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise _Fail(f"can't read {path}: {e}") from e
    return doc if isinstance(doc, list) else []


def _cmd_schemas(a: argparse.Namespace) -> None:
    schemas = _staged("CIVEX_SCHEMAS")
    if a.action == "get":
        for sc in schemas:
            if sc["name"] == a.name:
                print(json.dumps(sc, default=str))
                return
        raise _Fail(f"no schema '{a.name}' (`civex schemas --names` lists them)")
    for sc in schemas:
        print(sc["name"] if a.names else json.dumps(sc, default=str))


def _cmd_collections(a: argparse.Namespace) -> None:
    for c in _staged("CIVEX_COLLECTIONS"):
        print(c["name"] if a.names else json.dumps(c, default=str))


def _cmd_file(a: argparse.Namespace) -> None:
    if a.action == "get":
        _file_name(a.field, "field")
        path = _staged_file(a.id, a.field)
        if path is None:
            if not os.environ.get("CIVEX_SOCKET"):
                own = any(r["id"] == a.id for r in _records())
                raise _Fail(
                    f"record {a.id} has no file in '{a.field}' here (is it a file "
                    "field, and does the step's `files:` leave it out?)"
                    if own
                    else f"no record {a.id} in this step's records (fetching "
                    "another record's file needs the workflow's "
                    "`needs.capabilities` to list 'find_records' or 'read')"
                )
            print(_fetch(_record_id(a.id), a.field, a.to))
        elif a.to:
            shutil.copyfile(path, a.to)
            print(a.to)
        else:
            print(path)
    else:
        _known(a.id)
        src = Path(a.path)
        if not src.is_file():
            raise _Fail(f"{a.path} isn't a file")
        name = a.name or src.name
        if "/" in name or name in ("", ".", ".."):
            raise _Fail(f"'{name}' isn't a file name")
        rel = Path(FILES_DIR) / a.id / a.field / name
        dest = _out() / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        _append(
            {
                "op": "attach",
                "record": a.id,
                "field": a.field,
                "path": rel.as_posix(),
                "filename": name,
            }
        )


def _file_name(name: str, what: str) -> str:
    if not name or name in (".", "..") or any(c in name for c in "/\\\0"):
        raise _Fail(f"'{name}' isn't a {what} name")
    return name


def _staged_file(rid: str, field: str) -> Path | None:
    """The file of one of the step's own records: an earlier step's attached
    one, else the one staged for it; None when it isn't here."""
    if not any(r["id"] == rid for r in _records()):
        return None
    pending = _pending()["_files"].get((rid, field))
    if pending:
        return Path(pending)
    folder = Path(_env("CIVEX_INPUT_DIR")) / rid / field
    found = (
        sorted(p for p in folder.glob("*") if p.is_file()) if folder.is_dir() else []
    )
    return found[0] if found else None


def _piece(
    path: str, rid: str, field: str, offset: int, length: int, sha: str | None
) -> tuple[dict[str, Any], bytes]:
    """One piece of a record's file from the host: its header and bytes."""
    request = {
        "v": FIND_VERSION,
        "op": "file",
        "record": rid,
        "field": field,
        "offset": offset,
        "length": length,
        "sha256": sha,
    }
    sock = _connect(path, request)
    try:
        with sock.makefile("rb") as f:
            raw = f.readline(MAX_RESPONSE_LINE + 1)
            if not raw.endswith(b"\n"):
                raise _Fail("the host's answer ended before its first line")
            try:
                header = json.loads(raw)
            except json.JSONDecodeError:
                raise _Fail("the host's answer isn't JSON") from None
            if not isinstance(header, dict):
                raise _Fail("the host's answer isn't JSON")
            _refused(header, "file")
            n = header.get("length")
            if not isinstance(n, int) or n < 0 or n > min(length, FILE_CHUNK):
                raise _Fail("the host's answer is larger than the most allowed")
            data = f.read(n)
    except (OSError, TimeoutError) as e:
        raise _Fail(f"can't reach the host's socket ({path}): {e}") from e
    finally:
        sock.close()
    if len(data) != n:
        raise _Fail("the host's answer ended before the file's bytes")
    size, got = header.get("size"), header.get("sha256")
    if not isinstance(size, int) or not isinstance(got, str) or not _SHA256.match(got):
        raise _Fail("the host's answer doesn't say what the file is")
    if size > MAX_FILE_BYTES:
        raise _Fail(
            f"the file in '{field}' of record {rid} is {size} bytes: the most a "
            f"step may fetch is {MAX_FILE_BYTES}"
        )
    if sha is not None and got != sha:
        raise _Fail(f"the file in '{field}' of record {rid} changed while it came")
    return header, data


def _fetch(rid: str, field: str, to: str | None) -> Path:
    """Record `rid`'s file in `field`, fetched through the host's socket a
    piece at a time into `to`, or into the step's temporary folder (kept there
    by its content, so asking again costs one small request). Written to a
    `.part` file, checked against its sha256, then put in place."""
    path = _socket("`file get` of a record that isn't the step's own")
    head, _ = _piece(path, rid, field, 0, 0, None)
    size, sha = head["size"], head["sha256"]
    name = Path(str(head.get("filename") or "")).name
    if name in ("", ".", ".."):
        name = "file"
    cached = Path(tempfile.gettempdir()) / FETCHED_DIR / sha / name
    if (
        cached.is_file()
        and cached.stat().st_size == size
        and file_sha256(cached) == sha
    ):
        if to is None:
            return cached
        shutil.copyfile(cached, to)
        return Path(to)
    dest = Path(to) if to else cached
    dest.parent.mkdir(parents=True, exist_ok=True)
    # its own name: two fetches of the same file never write into one another
    part = dest.with_name(f".{dest.name}.{os.getpid()}.{os.urandom(4).hex()}.part")
    import hashlib

    h = hashlib.sha256()
    try:
        with part.open("wb") as out:
            offset = 0
            while offset < size:
                _, data = _piece(path, rid, field, offset, FILE_CHUNK, sha)
                if not data:
                    raise _Fail("the host's answer ended before the file did")
                out.write(data)
                h.update(data)
                offset += len(data)
        if offset != size or h.hexdigest() != sha:
            raise _Fail(f"the file in '{field}' of record {rid} didn't arrive whole")
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
    return dest


def _artifacts() -> Path:
    return Path(_env("CIVEX_ARTIFACTS"))


def _artifact_name(name: str) -> str:
    if not valid_artifact_name(name):
        raise _Fail(
            f"'{name}' isn't an artifact name: letters, digits, '.', '_' and '-' "
            "(at most 100), starting with a letter or digit"
        )
    return name


def _cmd_artifact(a: argparse.Namespace) -> None:
    if a.action == "upload":
        name = _artifact_name(a.name)
        dest = _artifacts() / name
        count = 0
        for item in a.paths:
            src = Path(item)
            if src.is_symlink() or not src.exists():
                raise _Fail(f"{item} isn't a file or folder")
            if src.is_dir():
                found = [
                    (p, Path(src.name) / p.relative_to(src))
                    for p in artifact_files(src)
                ]
            elif src.is_file():
                found = [(src, Path(src.name))]
            else:
                raise _Fail(f"{item} isn't a file or folder")
            for path, rel in found:
                target = dest / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
                count += 1
        if not count:
            raise _Fail("nothing to upload: no files in " + " ".join(a.paths))
        print(f"{name}: {count} file(s)")
        return
    if a.action == "list":
        for root in (_artifacts(), _artifacts_in()):
            if root is None or not root.is_dir():
                continue
            for d in sorted(p for p in root.iterdir() if p.is_dir()):
                print(d.name)
        return
    name = _artifact_name(a.name)
    src, manifest = _find_artifact(name)
    dest = Path(a.dest) if a.dest else Path(name)
    if manifest is not None:
        for f in manifest["files"]:
            path = src / f["path"]
            if not path.is_file() or file_sha256(path) != f["sha256"]:
                raise _Fail(
                    f"artifact '{name}': {f['path']} doesn't match its manifest"
                )
    count = 0
    for path in artifact_files(src):
        target = dest / path.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        count += 1
    print(f"{dest}: {count} file(s)")


def _artifacts_in() -> Path | None:
    given = os.environ.get("CIVEX_ARTIFACTS_IN")
    return Path(given) if given else None


def _find_artifact(name: str) -> tuple[Path, dict[str, Any] | None]:
    """Where artifact `name`'s files are: this job's own folder first (plain
    files), else an earlier job's, kept by the host (with its manifest)."""
    own = _artifacts() / name
    if own.is_dir() and not own.is_symlink():
        return own, None
    root = _artifacts_in()
    if root is not None:
        kept = root / name
        try:
            manifest = json.loads((kept / ARTIFACT_MANIFEST).read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest = None
        if isinstance(manifest, dict) and (kept / ARTIFACT_FILES).is_dir():
            return kept / ARTIFACT_FILES, manifest
    raise _Fail(f"no artifact '{name}' (an earlier job's, or this job's own)")


def _cmd_warn(a: argparse.Namespace) -> None:
    text = " ".join(a.message)
    _append({"op": "warn", **note(text, a.record)})
    print(f"warning: {text}", file=sys.stderr, flush=True)


def _cmd_fail(a: argparse.Namespace) -> None:
    text = " ".join(a.message)
    _append({"op": "fail", **note(text, a.record)})
    print(f"failed: {text}", file=sys.stderr, flush=True)
    raise _Exit(1)


def _cmd_log(a: argparse.Namespace) -> None:
    # The step's log is its stderr (live on a host), so this is only a line there.
    print(" ".join(a.message), file=sys.stderr, flush=True)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="civex",
        description="Read a workflow step's records and say what it changes. "
        "The host applies it after the step; only the live reads (`records "
        "find`, and `records get`/`file get` of other records) ask the host "
        "anything while the step runs.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser(
        "records", help="list, find, get, set, create or delete records"
    )
    rs = rec.add_subparsers(dest="action", required=True)
    ls = rs.add_parser("list", help="the records, one JSON line each")
    ls.add_argument("--schema")
    ls.add_argument("--ids", action="store_true", help="only the ids")
    gt = rs.add_parser(
        "get",
        help="one record as JSON (another than the step's own: live, needs a "
        "capability)",
    )
    gt.add_argument("id")
    gt.add_argument("--field", help="print only this field's value")
    gt.add_argument("--parent", action="store_true", help="the record's parent instead")
    st = rs.add_parser("set", help="set fields: name=text, name:=json, name@=file")
    st.add_argument("id")
    st.add_argument("pairs", nargs="+")
    fd = rs.add_parser(
        "find", help="records of a schema, live, as JSON lines (needs a capability)"
    )
    fd.add_argument("schema")
    fd.add_argument(
        "--where", "-w", action="append", help="only records with field=value; repeat"
    )
    fd.add_argument(
        "--limit",
        "-n",
        type=int,
        default=DEFAULT_FIND_LIMIT,
        help=f"the most records (default {DEFAULT_FIND_LIMIT})",
    )
    fd.add_argument("--fields", help="only these fields, a,b,c")
    dl = rs.add_parser("delete", help="delete records of this step, after it")
    dl.add_argument("ids", nargs="+")
    cr = rs.add_parser("create", help="create a record of a schema")
    cr.add_argument("schema")
    cr.add_argument("pairs", nargs="*")
    cr.add_argument("--collection")
    cr.add_argument("--parent")
    rec.set_defaults(run=_cmd_records)
    sc = sub.add_parser("schemas", help="the project's schemas and their fields")
    ss = sc.add_subparsers(dest="action")
    sg = ss.add_parser("get", help="one schema with its fields, as JSON")
    sg.add_argument("name")
    sc.add_argument("--names", action="store_true", help="only the names")
    sc.set_defaults(run=_cmd_schemas)
    co = sub.add_parser("collections", help="the collections this run may write to")
    co.add_argument("--names", action="store_true", help="only the names")
    co.set_defaults(run=_cmd_collections)
    fl = sub.add_parser("file", help="get or put a record's file field")
    fs = fl.add_subparsers(dest="action", required=True)
    fg = fs.add_parser(
        "get",
        help="print the path of a record's file (another than the step's own: "
        "fetched live, needs a capability)",
    )
    fg.add_argument("id")
    fg.add_argument("field")
    fg.add_argument("--to", help="copy it here instead")
    fp = fs.add_parser("put", help="attach a file to a record's field")
    fp.add_argument("id")
    fp.add_argument("field")
    fp.add_argument("path")
    fp.add_argument("--name", help="the filename to store (default: the file's own)")
    fl.set_defaults(run=_cmd_file)
    ar = sub.add_parser("artifact", help="keep files with the run, or get one back")
    asub = ar.add_subparsers(dest="action", required=True)
    au = asub.add_parser("upload", help="keep files or folders as artifact NAME")
    au.add_argument("name")
    au.add_argument("paths", nargs="+")
    ag = asub.add_parser("get", help="copy artifact NAME to DEST (default ./NAME)")
    ag.add_argument("name")
    ag.add_argument("dest", nargs="?")
    asub.add_parser("list", help="the names of the artifacts you can get")
    ar.set_defaults(run=_cmd_artifact)
    lg = sub.add_parser("log", help="add a line to the step's log")
    lg.add_argument("message", nargs="+")
    lg.set_defaults(run=_cmd_log)
    for name, what, run in (
        ("warn", "keep going, but flag it on the run", _cmd_warn),
        ("fail", "stop this step and fail the run with this message", _cmd_fail),
    ):
        w = sub.add_parser(name, help=what)
        w.add_argument("message", nargs="+")
        w.add_argument("--record", help="the record this is about (its id)")
        w.set_defaults(run=run)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        args.run(args)
    except (_Fail, ChangesError) as e:
        print(f"civex: {e}", file=sys.stderr)
        return 1
    except _Exit as e:
        return e.code
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
