"""Files a workflow needs that are only on the server this project follows.

A device synced to a server can hold records whose files another device added
and this one hasn't downloaded yet. A run downloads the ones its steps need
before it starts (`bring_here`), through the same fetch as opening a file; a
test (`trial.try_workflow`) changes nothing without asking, so it only says
which they are (`not_here`) and the person chooses to download them.

On a host nothing changes: it follows no server, so a file is in its store or
not on the host yet, and there is nothing to download it from."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.workflows.definition import WorkflowDef


def _refs(value: Any) -> list[dict[str, Any]]:
    items = value if isinstance(value, list) else [value]
    return [
        v
        for v in items
        if isinstance(v, dict) and isinstance(v.get("sha256"), str) and "filename" in v
    ]


def needed(
    wf: WorkflowDef, records: list[Any], only_step: str | None = None
) -> list[dict[str, Any]]:
    """The files of `records` the workflow's steps are given, one entry per
    file: `{record_id, sha256, filename, size}`. A program step is given the
    file fields it names in `files` (all of them when it names none); any step
    is given a field it takes as an input (`__record__.<field>`). `only_step`:
    just that step's."""
    every = False
    fields: set[str] = set()
    for step in wf.steps:
        if only_step is not None and step.id != only_step:
            continue
        if step.run is not None:
            if step.run.files is None:
                every = True
            else:
                fields.update(step.run.files)
        for source in step.inputs.values():
            head, _, field = str(source).partition(".")
            if head == "__record__" and field:
                fields.add(field)
    out: dict[str, dict[str, Any]] = {}
    for rec in records:
        for name, value in (rec.data or {}).items():
            if not (every or name in fields):
                continue
            for ref in _refs(value):
                out.setdefault(
                    ref["sha256"],
                    {
                        "record_id": str(rec.id),
                        "sha256": ref["sha256"],
                        "filename": str(ref["filename"]),
                        "size": ref.get("size"),
                    },
                )
    return list(out.values())


def not_here(ctx: AppContext, files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Those of `files` this computer hasn't got but could download from the
    server it follows (none where it follows no server, as on a host)."""
    if not files or not ctx.sync_svc.fetches_files:
        return []
    have = ctx.file_svc.exists_many(f["sha256"] for f in files)
    return [f for f in files if f["sha256"] not in have]


def bring_here(ctx: AppContext, files: list[dict[str, Any]]) -> None:
    """Download those of `files` that are only on the server, saying so in the
    run's log (stdout). Commits what arrived, so it must run before the run's
    own writes begin. A file that can't come is left out, said in the log: the
    step that needs it says why it can't have it."""
    from civex.domain.sync import SyncError

    missing = not_here(ctx, files)
    if not missing:
        return
    for f in missing:
        print(f"Downloading {f['filename']} from the server")
    try:
        report = ctx.sync_svc.fetch_files(shas=[f["sha256"] for f in missing])
    except SyncError as e:
        print(f"The server can't be reached to download them: {e}")
        return
    ctx.commit()
    absent = set(report.absent)
    if not absent:
        return
    why = ctx.sync_svc.not_here_reasons(sorted(absent))
    for f in missing:
        if f["sha256"] in absent:
            reason, _ = why.get(f["sha256"], ("It isn't on the server yet.", ""))
            print(f"{f['filename']} couldn't be downloaded: {reason}")
