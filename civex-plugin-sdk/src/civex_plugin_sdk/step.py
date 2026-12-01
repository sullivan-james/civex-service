"""Write a workflow step as a plain function.

    # /// script
    # dependencies = ["civex-plugin-sdk"]
    # ///
    from civex_plugin_sdk.step import step

    @step
    def run(rec):
        rec.name = rec.name.strip()

The function is called once per record. `rec.<field>` reads (and assigns)
a field, `rec["odd name"]` does the same for names that aren't identifiers,
`rec.id` and `rec.schema` say what it is, `rec.context` the fields from
above the record (the step's `context:`), `rec.lookup["model"]` the path of a
file its `lookup:` fetched, `rec.files["audio"]` is the path of
the file in a file field, and `rec.add_file("audio16", path)` attaches a file
you wrote (put it under `out_dir`). `@step(batch=True)` gets all the records
at once (`def run(records)`). A function that takes a second argument is given
the step's `params`. Anything else (creating records, logging) is on `ctx`:
`ctx.create(schema, fields, collection=None, parent=None)`, `ctx.log(text)`,
`ctx.out_dir`.

Nothing is committed from here: the answer is the changes asked for, which
the host applies (or only shows, for a preview). This is the language-neutral
JSON contract of civex steps, so any language can do the same; this module
only saves you the JSON. Standard library only.
"""

# ruff: noqa: D101, D102, D105, D107  (small public surface, documented in the module docstring)
from __future__ import annotations

import atexit
import inspect
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any, Callable

CONTRACT_VERSION = 1


class Record:
    def __init__(self, raw: dict[str, Any], root: Path, changes: "Changes") -> None:
        object.__setattr__(self, "_raw", raw)
        object.__setattr__(self, "_root", root)
        object.__setattr__(self, "_changes", changes)

    @property
    def id(self) -> str:
        return self._raw["id"]

    @property
    def schema(self) -> str:
        return self._raw["schema"]

    @property
    def fields(self) -> dict[str, Any]:
        return {**self._raw["fields"], **self._changes.set.get(self.id, {})}

    @property
    def files(self) -> dict[str, Path]:
        return {k: self._root / v for k, v in self._raw["files"].items()}

    @property
    def context(self) -> dict[str, Any]:
        """Fields of records above this one, as the step's `context` names them."""
        return self._raw.get("context") or {}

    @property
    def lookup(self) -> dict[str, Path]:
        """Paths of the files the step's `lookup`s fetched for this record."""
        return {k: self._root / v for k, v in (self._raw.get("lookup") or {}).items()}

    def __getitem__(self, name: str) -> Any:
        return self.fields[name]

    def __setitem__(self, name: str, value: Any) -> None:
        self._changes.set.setdefault(self.id, {})[name] = value

    def __getattr__(self, name: str) -> Any:
        try:
            return self.fields[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value

    def add_file(
        self, field: str, path: str | Path, filename: str | None = None
    ) -> None:
        p = Path(path)
        out = self._changes.out_dir
        try:
            rel = p.resolve().relative_to(out.resolve())
        except ValueError:
            raise ValueError(f"write {p} under out_dir ({out})") from None
        self._changes.files.append(
            {
                "record": self.id,
                "field": field,
                "path": rel.as_posix(),
                "filename": filename,
            }
        )


class Changes:
    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.set: dict[str, dict[str, Any]] = {}
        self.create: list[dict[str, Any]] = []
        self.files: list[dict[str, Any]] = []
        self.log: list[str] = []

    def answer(self) -> dict[str, Any]:
        return {
            "set": self.set,
            "create": self.create,
            "files": self.files,
            "log": self.log,
        }


class Ctx:
    def __init__(self, changes: Changes, request: dict[str, Any]) -> None:
        self._changes = changes
        self.workflow = request["context"].get("workflow")
        self.step = request["context"].get("step")
        self.run_id = request["context"].get("run_id")
        self.params: dict[str, Any] = request.get("params") or {}
        self.inputs: dict[str, Any] = request.get("inputs") or {}
        self.out_dir = changes.out_dir

    def log(self, text: Any) -> None:
        self._changes.log.append(str(text))

    def create(
        self,
        schema: str,
        fields: dict[str, Any],
        collection: str | None = None,
        parent: str | None = None,
    ) -> None:
        self._changes.create.append(
            {
                "schema": schema,
                "collection": collection,
                "fields": fields,
                "parent": parent,
            }
        )


def handle(
    fn: Callable[..., Any], request: dict[str, Any], batch: bool
) -> dict[str, Any]:
    """Run `fn` over a request and return the answer.

    What `@step` does with stdin/stdout, here for tests and other hosts.
    """
    root = Path(request["context"]["root"])
    changes = Changes(root / request["context"].get("out", "out"))
    ctx = Ctx(changes, request)
    records = [Record(r, root, changes) for r in request["records"]]
    takes_params = len(inspect.signature(fn).parameters) > 1
    args = (ctx.params,) if takes_params else ()
    if batch:
        fn(records, *args)
    else:
        for rec in records:
            fn(rec, *args)
    return changes.answer()


_registered: dict[str, Any] = {}


def serve(fn: Callable[..., Any], batch: bool = False) -> None:
    """Read one request from stdin, write the answer to stdout."""
    request = json.load(sys.stdin)
    if request.get("contract") != CONTRACT_VERSION:
        raise SystemExit(f"this step speaks contract {CONTRACT_VERSION}")
    # Anything the step prints belongs to the log, not the answer.
    real_out = sys.stdout
    sys.stdout = sys.stderr
    try:
        answer = handle(fn, request, batch)
    finally:
        sys.stdout = real_out
    json.dump(answer, real_out, default=str)
    real_out.write("\n")
    real_out.flush()


def step(fn: Callable[..., Any] | None = None, *, batch: bool = False) -> Any:
    """Mark the function a civex step.

    When the script is run (not imported), the step is served when it
    finishes loading.
    """

    def wrap(f: Callable[..., Any]) -> Callable[..., Any]:
        if f.__module__ == "__main__":
            _registered["fn"], _registered["batch"] = f, batch
            if "hook" not in _registered:
                _registered["hook"] = True
                atexit.register(_serve_registered)
        return f

    return wrap(fn) if fn is not None else wrap


def _serve_registered() -> None:
    try:
        serve(_registered["fn"], _registered["batch"])
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
