"""One of civex's own steps, run the way a workflow runs it: by the executor,
given what a step above it gave."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from civex.workflows import executor, ports
from civex.workflows.definition import WorkflowDef
from civex.workflows.run_folder import new_run_dir
from civex.workflows.workflow_context import WorkflowContext
from workflows.tasks import read_rows

SAVE, RECORDS = "civex/save", "civex/records"


def about(ctx: Any, record: Any = None, records: list[Any] | None = None, **kw: Any):
    """The context of a run about `record` (or several `records`)."""
    records = records or ([record] if record is not None else [])
    dataset = ctx.collection_svc.get_by_id(records[0].dataset_id) if records else None
    batch = records if len(records) > 1 else None
    first = records[0] if records else None
    return WorkflowContext(
        record=first,
        dataset=dataset,
        _app_ctx=ctx,
        batch=batch,
        workflow_name="w",
        **kw,
    )


class Ran:
    """What the step's row says, and the ports it gave (`rows`, `folder`)."""

    def __init__(self, row: dict[str, Any], gave: dict, store: ports.PortStore) -> None:
        self.outputs: dict[str, Any] = row["outputs"]
        self.row, self._gave, self._store = row, gave, store

    def table(self, name: str = "table") -> tuple[dict[str, str], list[dict[str, Any]]]:
        port = self._gave[name]
        types = dict(port.types)
        path = self._store.path(port.files[0].sha256)
        return types, read_rows(path, types)

    def files(self, name: str = "files") -> dict[str, bytes]:
        port = self._gave[name]
        return {
            f.path[len(name) + 1 :]: self._store.path(f.sha256).read_bytes()
            for f in port.files
        }

    def value(self, name: str = "value") -> str:
        return self._gave[name] and ports.read_value(
            self._store.path(self._gave[name].files[0].sha256)
        )


def run_step(
    wf_ctx: WorkflowContext,
    uses: str,
    config: dict[str, Any] | None = None,
    *,
    rows: Iterable[dict[str, Any]] | None = None,
    types: dict[str, str] | None = None,
    files: dict[str, bytes] | None = None,
    value: str | None = None,
) -> Ran:
    """Run `uses`, given a table of `rows` (every column text unless `types`
    says), `files` (path -> bytes) and a `value`."""
    # A run of its own: what an earlier step of the test did is over.
    wf_ctx.pending = type(wf_ctx.pending)()
    wf_ctx.changes = type(wf_ctx.changes)()
    store = executor.port_store(wf_ctx, new_run_dir() / "ports")
    have: dict[str, Any] = {}
    with store.workspace() as side:
        if rows is not None:
            rows = list(rows)
            columns = dict.fromkeys(c for r in rows for c in r)
            dtypes = {c: (types or {}).get(c, "string") for c in columns}
            ports.write_table(side / "rows.csv", dtypes, rows)
            have["rows"] = ports.read_port(side, "rows", "table")
        if files is not None:
            (side / "files").mkdir()
            for rel, data in files.items():
                path = Path(side, "files", rel)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            have["files"] = ports.read_port(side, "files", "files")
        for port in have.values():
            store.put(side, port)
    if value is not None:
        have["value"] = store.put_value("value", value)
    given = {
        "id": "given",
        "run": "true",
        "gives": {n: p.kind for n, p in have.items()},
    }
    given["gives"] = {n: {"kind": k} for n, k in given["gives"].items()}
    step = {"id": "s", "uses": uses, "gets": list(have), "config": config or {}}
    wf = WorkflowDef.model_validate(
        {"format": 2, "name": "w", "steps": [given, step] if have else [step]}
    )
    kept = {"given": have} if have else {}
    row = executor.run(wf, wf_ctx, only_step="s", gave=kept, store=store)[-1]
    return Ran(row, kept["s"], store)


def reasons(outputs: dict[str, Any]) -> dict[str, int]:
    """Why rows were left out: reason -> how many."""
    return {g["reason"]: g["count"] for g in outputs["not_saved"]}
