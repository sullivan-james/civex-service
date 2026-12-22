"""Trying a workflow on a record without keeping anything it does.

A trial runs the workflow exactly as a real run would (the same executor, the
same runner, the same checks on every write), inside a SAVEPOINT that is
always rolled back (`AppContext.validation_scope`), and reports what the run
*would* have done: each record it created, changed or deleted with its fields
before and after, the runs its saves would have started, and the steps as a
run's page shows them. Nothing it writes stays: not the records, not their
history, not the runs its saves queue.

What a rollback can't take back: a plugin that reaches outside civex (sends a
request, writes a file of its own) does so for real, and the bytes of a file a
step stores stay in the object store with nothing pointing at them, for the
next clean-up to remove.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from civex.domain.crosswalk.frictionless import Port
from civex.domain.dtos import ErrorEnvelope, RecordDTO
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.features import LOCAL_WORKFLOWS
from civex.domain.file_refs import without_file_locations
from civex.workflows import trial_cache
from civex.workflows.logs import collapse

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.workflows.definition import WorkflowDef

# How many pending runs are looked at to tell which ones the trial queued.
_PENDING_LOOKED_AT = 1000

# What one trial answer may hold, however much the workflow touched: it is
# built in memory and sent to the page whole. The tried record comes first, so
# the cut falls on the others; the totals say how much was left out.
MAX_CHANGES = 50  # records per trial answer
MAX_FIELDS = 100  # changed values per record
MAX_VALUE_CHARS = 2000  # of one text value
MAX_VALUE_ITEMS = 100  # of one list value
MAX_LOG_LINES = 1000  # a step's printed lines, per step
MAX_NOTES = 200  # `civex warn` / `civex fail` notes, per step
MAX_LOG_CHARS = 200_000  # of the trial's own log
MAX_PREVIEWS = 5  # file previews per record
PREVIEW_TEXT_BYTES = 4096  # a text file is previewed by its first bytes
PREVIEW_IMAGE_BYTES = 64 * 1024  # an image only when it is this small
_TEXT_FILES = frozenset(
    {".txt", ".csv", ".tsv", ".json", ".md", ".log", ".yaml", ".yml", ".py"}
)
# Raster only: an SVG can carry script, so it is never previewed.
_IMAGE_FILES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


@dataclass
class FieldChange:
    field: str
    label: str
    dtype: str | None
    before: Any
    after: Any
    # A long value was cut to `MAX_VALUE_CHARS` / `MAX_VALUE_ITEMS`.
    clipped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "label": self.label,
            "dtype": self.dtype,
            "before": self.before,
            "after": self.after,
            "clipped": self.clipped,
        }


@dataclass
class RecordChange:
    """One record the trial touched: `action` is created, updated or deleted;
    `fields` only the values that differ (for a created record, those it set)."""

    record_id: str
    schema_name: str | None
    name: str | None
    action: str
    fields: list[FieldChange] = field(default_factory=list)
    # Changed values left out past `MAX_FIELDS`.
    more_fields: int = 0
    # {sha256 of a file the run would store: {kind: "text" | "image", ...}}
    # for the small ones (see `file_preview`); the page shows them inline.
    previews: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "schema_name": self.schema_name,
            "name": self.name,
            "action": self.action,
            "fields": [f.to_dict() for f in self.fields],
            "more_fields": self.more_fields,
            "previews": self.previews,
        }


@dataclass
class TrialResult:
    ok: bool
    steps: list[dict[str, Any]]
    changes: list[RecordChange]
    # {workflow: how many runs} the trial's saves would have queued.
    would_start: dict[str, int]
    error: dict[str, Any] | None = None
    log: str | None = None
    # Records the run touched beyond `MAX_CHANGES`, not shown.
    more_changes: int = 0
    # The changes shown are what the steps tried would change: no Apply step
    # ran after them (a test of one code step), so a run would write them
    # only at its Apply.
    unapplied: bool = False
    # Files the steps need that are only on the server this project follows
    # (`{record_id, sha256, filename, size}`): the test didn't run, since
    # downloading them is a change the person chooses.
    files_not_here: list[dict[str, Any]] = field(default_factory=list)
    # Changes the workflow's `permissions.data` does not let a run save (left
    # out of `changes`, as a run leaves them out), and what the trial wanted to change, as
    # `may_change` entries ("Use what the test changed").
    not_allowed: list[dict[str, Any]] = field(default_factory=list)
    wanted: list[dict[str, Any]] = field(default_factory=list)
    # What a run would save, per kind and field (`ChangeGate.save_stage`).
    save: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "steps": self.steps,
            "changes": [c.to_dict() for c in self.changes],
            "more_changes": self.more_changes,
            "unapplied": self.unapplied,
            "would_start": self.would_start,
            "error": self.error,
            "log": self.log,
            "files_not_here": self.files_not_here,
            "not_allowed": self.not_allowed,
            "wanted": self.wanted,
            "save": self.save,
        }


def try_workflow(
    ctx: AppContext,
    wf: WorkflowDef,
    record_id: str,
    input_data: dict[str, dict[str, Any]] | None = None,
    scripts: dict[str, str] | None = None,
    should_stop: Callable[[], bool] | None = None,
    only_step: str | None = None,
    wrote: bool = False,
    live: Any = None,
) -> TrialResult:
    """Run `wf` on the record `record_id` and undo it, reporting what it did.
    `wrote`: the caller has written in this transaction already (a record
    made up for the trial), so it must be held while a step waits.
    `live` (`civex.workflows.live.LiveSteps`) is told each step's state as it
    goes, and a step's last lines while it runs here.

    `only_step`: run just that step (and, when the last Try's outputs for them
    are not kept or have gone stale, the steps it needs before it): "run this
    step". What a Try gave is kept for it (`trial_cache`).

    Raises NotFoundError for no such record and ValidationError for a record
    the workflow isn't for (the same rule as a manual run). A workflow that
    fails part way is not an error here: the result says which step and why,
    with what the steps before it did."""
    from civex.workflows.workflow_context import WorkflowContext
    from civex.workflows import executor
    from civex.workflows.live import watching
    from civex.workflows.logs import capture_output, concise
    from civex.workflows.run_folder import new_run_dir

    record = ctx.record_svc.get(record_id)
    if record.deleted_at is not None:
        raise ValidationError("That record is deleted, so a workflow can't run on it.")
    if only_step is not None and only_step not in {s.id for s in wf.steps}:
        raise ValidationError(f"There is no step '{only_step}' to run.")
    dataset = ctx.collection_svc._datasets.get_by_id(record.dataset_id)
    if dataset is None:
        raise NotFoundError("The record's collection was not found")

    # A test changes nothing without asking, downloading included: when the
    # steps need files that are only on the server, it says which and stops
    # before anything runs.
    from civex.workflows import remote_files

    away = remote_files.not_here(ctx, remote_files.needed(wf, [record], only_step))
    if away:
        n = len(away)
        return TrialResult(
            ok=False,
            steps=[],
            changes=[],
            would_start={},
            error=ErrorEnvelope(
                kind="files_not_here",
                message=(
                    f"{away[0]['filename']} isn't on this computer."
                    if n == 1
                    else f"{n} files aren't on this computer."
                ),
            ).to_dict(),
            files_not_here=away,
        )

    key = (wf.name, str(record.id))
    given = (input_data or {}).get("__input__") or {}
    declared = wf.inputs or {}
    values = {
        k: v for k, v in given.items() if k in declared and declared[k].type == "value"
    }
    fps = trial_cache.fingerprints(wf, record, scripts, values)
    root = getattr(ctx.project, "trial_cache_dir", None)
    gave: dict[str, dict[str, Port]] = {}
    run_dir = new_run_dir()
    steps: list[dict[str, Any]] = []
    error: dict[str, Any] | None = None
    unapplied = False
    after: dict[str, RecordDTO | None] = {}
    would_start: dict[str, int] = {}
    with capture_output() as log_buf:
        with ctx.validation_scope() as scope:
            pending_before = _pending_ids(ctx)
            wf_ctx = WorkflowContext(
                record=record,
                dataset=dataset,
                _app_ctx=ctx,
                workflow_name=wf.name,
                # A server workflow tried here runs its built-in steps; its
                # program steps wait for a host's runner (see `runner_for`).
                # (a host that runs nothing on its own machine never falls
                # back to it, whatever the workflow says).
                place="device" if LOCAL_WORKFLOWS in ctx.project.features else "server",
                script_overrides=dict(scripts or {}),
                trial_scope=scope,
                # Files the caller stored for the run's inputs are not yet
                # committed anywhere: the transaction can't be let go of.
                wrote=wrote or bool(input_data),
                run_dir=run_dir,
            )
            store = executor.port_store(wf_ctx, run_dir / "ports")
            if only_step is not None:
                gave = trial_cache.seed(key, wf, fps, store, only_step, root)
            try:
                with watching(live):
                    steps = executor.run(
                        wf,
                        wf_ctx,
                        input_data,
                        default_timeout_seconds=ctx.config.workflows.step_timeout,
                        should_stop=should_stop,
                        only_step=only_step,
                        gave=gave,
                        store=store,
                    )
                if wf_ctx.pending:
                    # Shown as the step would leave them; rolled back below.
                    unapplied = True
                    wf_ctx.pending.apply(wf_ctx)
            except Exception as e:
                steps = getattr(e, "step_executions", None) or []
                envelope = getattr(e, "envelope", None) or ErrorEnvelope.from_exception(
                    e
                )
                error = envelope.to_dict()
            try:
                trial_cache.remember(
                    key, wf, fps, store, gave, keep=only_step is not None, root=root
                )
            finally:
                shutil.rmtree(run_dir, ignore_errors=True)
            touched_all = [a["record_id"] for a in wf_ctx.affected_records]
            # The tried record first, then the order they were touched in.
            touched_all.sort(key=lambda rid: rid != str(record.id))
            touched = touched_all[:MAX_CHANGES]
            more_changes = len(touched_all) - len(touched)
            for rid in touched:
                after[rid] = _live(ctx, rid)
            for job in ctx.job_svc.list_jobs(
                status="pending", limit=_PENDING_LOOKED_AT
            ):
                if job.id not in pending_before:
                    would_start[job.workflow_name] = (
                        would_start.get(job.workflow_name, 0) + 1
                    )
        # Rolled back: what is read now is how things were before the run.
        changes = [_change(ctx, rid, _live(ctx, rid), after[rid]) for rid in touched]
    return TrialResult(
        ok=error is None,
        steps=steps,
        changes=[c for c in changes if c is not None],
        would_start=would_start,
        unapplied=unapplied,
        error=error,
        log=concise(log_buf.getvalue()) or None,
        more_changes=more_changes,
        not_allowed=wf_ctx.gate.refused if wf_ctx.gate is not None else [],
        wanted=wf_ctx.gate.wanted() if wf_ctx.gate is not None else [],
        save=wf_ctx.gate.save_stage() if wf_ctx.gate is not None else None,
    )


def _pending_ids(ctx: AppContext) -> set[Any]:
    return {
        job.id
        for job in ctx.job_svc.list_jobs(status="pending", limit=_PENDING_LOOKED_AT)
    }


def _live(ctx: AppContext, record_id: str) -> RecordDTO | None:
    try:
        record = ctx.record_svc.get(record_id)
    except NotFoundError:
        return None
    return None if record.deleted_at is not None else record


def _change(
    ctx: AppContext,
    record_id: str,
    before: RecordDTO | None,
    after: RecordDTO | None,
) -> RecordChange | None:
    if before is None and after is None:
        return None  # made and removed again within the run
    shown = after or before
    assert shown is not None
    action = "created" if before is None else "deleted" if after is None else "updated"
    old = without_file_locations(before.data) if before else {}
    new = without_file_locations(after.data) if after else {}
    fields: list[FieldChange] = []
    more = 0
    previews: dict[str, dict[str, Any]] = {}
    if action != "deleted":
        for name, label, dtype in _field_order(ctx, shown, old, new):
            o, n = old.get(name), new.get(name)
            if _same(o, n):
                continue
            if len(fields) >= MAX_FIELDS:
                more += 1
                continue
            (o, cut_o), (n, cut_n) = clip_value(o), clip_value(n)
            fields.append(FieldChange(name, label, dtype, o, n, cut_o or cut_n))
            _preview_new_files(ctx, o, n, previews)
        if action == "updated" and not fields:
            return None  # saved with the values it already had
    return RecordChange(
        record_id=record_id,
        schema_name=shown.schema_name,
        name=shown.natural_name,
        action=action,
        fields=fields,
        more_fields=more,
        previews=previews,
    )


def clip_value(value: Any) -> tuple[Any, bool]:
    """`value` with long text and long lists cut (`MAX_VALUE_CHARS`,
    `MAX_VALUE_ITEMS`), and whether anything was."""
    if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
        return value[:MAX_VALUE_CHARS], True
    if isinstance(value, list):
        cut = len(value) > MAX_VALUE_ITEMS
        out = []
        for item in value[:MAX_VALUE_ITEMS]:
            item, c = clip_value(item)
            out.append(item)
            cut = cut or c
        return out, cut
    if isinstance(value, dict):
        cut = False
        out_d = {}
        for k, item in value.items():
            item, c = clip_value(item)
            out_d[k] = item
            cut = cut or c
        return out_d, cut
    return value, False


def _file_refs(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value] if "sha256" in value and "filename" in value else []
    if isinstance(value, list):
        return [r for v in value for r in _file_refs(v)]
    return []


def _preview_new_files(
    ctx: AppContext, before: Any, after: Any, previews: dict[str, dict[str, Any]]
) -> None:
    """Add a preview for each file `after` holds that `before` did not."""
    had = {r["sha256"] for r in _file_refs(before)}
    for ref in _file_refs(after):
        sha = ref["sha256"]
        if sha in had or sha in previews or len(previews) >= MAX_PREVIEWS:
            continue
        shown = file_preview(ctx, ref)
        if shown is not None:
            previews[sha] = shown


def file_preview(ctx: AppContext, ref: dict[str, Any]) -> dict[str, Any] | None:
    """What a stored file looks like in a line of the page: `{kind: "text",
    text}` (its first bytes) or `{kind: "image", data_url}` (a small raster
    image), None for anything else or a file whose bytes aren't here. Reads at
    most the preview's own limit, never the whole file."""
    import base64
    import posixpath

    ext = posixpath.splitext(str(ref.get("filename") or ""))[1].lower()
    is_text = ext in _TEXT_FILES
    mime = _IMAGE_FILES.get(ext)
    if not is_text and mime is None:
        return None
    limit = PREVIEW_TEXT_BYTES if is_text else PREVIEW_IMAGE_BYTES
    size = ref.get("size")
    if mime is not None and (not isinstance(size, int) or size > limit):
        return None
    try:
        data = b""
        for chunk in ctx.file_svc.stream(ref["sha256"]):
            data += chunk
            if len(data) > limit:
                break
    except Exception:  # noqa: BLE001 - no bytes here means no preview, nothing else
        return None
    if mime is not None:
        if len(data) > limit:
            return None
        return {
            "kind": "image",
            "data_url": f"data:{mime};base64,{base64.b64encode(data).decode()}",
        }
    if b"\x00" in data:
        return None
    return {"kind": "text", "text": data[:limit].decode("utf-8", errors="replace")}


def clamp_changes(
    changes: list[dict[str, Any]], more: int = 0, first: str | None = None
) -> tuple[list[dict[str, Any]], int]:
    """A host's `changes` held to the same limits a local trial keeps (a host
    is not trusted to cap them): the record `first` leads, at most
    `MAX_CHANGES` records, `MAX_FIELDS` values each, long values cut, previews
    only the kinds and sizes `file_preview` makes. Returns the changes and how
    many records were left out in all."""
    ordered = sorted(changes, key=lambda c: c.get("record_id") != first)
    kept = ordered[:MAX_CHANGES]
    out: list[dict[str, Any]] = []
    for c in kept:
        fields = list(c.get("fields") or [])
        fields_kept: list[dict[str, Any]] = []
        for f in fields[:MAX_FIELDS]:
            (b, cut_b), (a, cut_a) = (
                clip_value(f.get("before")),
                clip_value(f.get("after")),
            )
            fields_kept.append(
                {
                    **f,
                    "before": b,
                    "after": a,
                    "clipped": bool(f.get("clipped")) or cut_b or cut_a,
                }
            )
        previews: dict[str, dict[str, Any]] = {}
        for sha, p in (c.get("previews") or {}).items():
            if len(previews) >= MAX_PREVIEWS or not isinstance(p, dict):
                break
            if p.get("kind") == "text" and isinstance(p.get("text"), str):
                previews[str(sha)] = {
                    "kind": "text",
                    "text": p["text"][:PREVIEW_TEXT_BYTES],
                }
            elif (
                p.get("kind") == "image"
                and isinstance(p.get("data_url"), str)
                and len(p["data_url"]) <= PREVIEW_IMAGE_BYTES * 2
                and p["data_url"].startswith(
                    tuple(f"data:{m};base64," for m in set(_IMAGE_FILES.values()))
                )
            ):
                previews[str(sha)] = {"kind": "image", "data_url": p["data_url"]}
        out.append(
            {
                **c,
                "fields": fields_kept,
                "more_fields": int(c.get("more_fields") or 0)
                + max(0, len(fields) - MAX_FIELDS),
                "previews": previews,
            }
        )
    return out, max(0, more) + len(ordered) - len(kept)


def _field_order(
    ctx: AppContext, record: RecordDTO, old: dict[str, Any], new: dict[str, Any]
) -> list[tuple[str, str, str | None]]:
    """(name, label, dtype) of every field either side has, in the schema's
    order, then any the schema doesn't know (as they are)."""
    out: list[tuple[str, str, str | None]] = []
    seen: set[str] = set()
    try:
        schema = ctx.schema_svc.get(record.schema_name) if record.schema_name else None
    except NotFoundError:
        schema = None
    if schema is not None:
        for rf in ctx.schema_svc.collect_fields(schema):
            f = rf.field
            if f.name in seen:
                continue
            seen.add(f.name)
            if f.name in old or f.name in new:
                out.append((f.name, f.display_name, f.dtype))
    for name in [*old, *new]:
        if name not in seen:
            seen.add(name)
            out.append((name, name, None))
    return out


_DERIVED = ("resolved_filename",)


def _same(a: Any, b: Any) -> bool:
    return _plain(a) == _plain(b)


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items() if k not in _DERIVED}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if value == "":
        return None
    return value


def clamp_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A host's steps with each one's printed lines, setup output and notes
    held to `MAX_LOG_LINES` and `MAX_NOTES` (the last lines, which are the
    ones that say why it stopped). Besides what a local trial says, a host may
    give each step what a run's step carries: `built` (how its environment was
    made, the fields of `hosted_runs.HostEnvironment`), `setup_log` (what its
    setup commands printed), `waited_seconds` and `prepared_seconds`."""
    out: list[dict[str, Any]] = []
    for st in steps:
        o = st.get("outputs")
        if isinstance(o, dict):
            o = dict(o)
            for key in ("log", "setup_log"):
                if isinstance(o.get(key), list):
                    lines = collapse([str(x) for x in o[key]])
                    o[key] = [x[:MAX_VALUE_CHARS] for x in lines[-MAX_LOG_LINES:]]
            if isinstance(o.get("notes"), list):
                o["notes"] = [str(x)[:MAX_VALUE_CHARS] for x in o["notes"][-MAX_NOTES:]]
            if isinstance(o.get("warnings"), list):
                o["warnings"] = o["warnings"][:MAX_NOTES]
            st = {**st, "outputs": o}
        built = st.get("built")
        if built is not None:
            st = {**st, "built": _clamp_built(built)}
        for key in ("waited_seconds", "prepared_seconds"):
            v = st.get(key)
            if v is not None and not (
                isinstance(v, (int, float)) and not isinstance(v, bool)
            ):
                st = {k: x for k, x in st.items() if k != key}
        out.append(st)
    return out


def _clamp_built(built: Any) -> dict[str, Any] | None:
    """A host's `built` held to `HostEnvironment`'s bounds (None: not a dict)."""
    from civex.workflows.hosted_runs import (
        MAX_FACT_CHARS,
        MAX_PACKAGES,
        MAX_SETUP_COMMANDS,
    )

    if not isinstance(built, dict):
        return None
    b: dict[str, Any] = {}
    for k, v in list(built.items())[:40]:
        if isinstance(v, str):
            b[str(k)] = v[:MAX_FACT_CHARS]
        elif v is None or isinstance(v, (bool, int, float)):
            b[str(k)] = v
    setup = built.get("setup")
    if isinstance(setup, list):
        b["setup"] = [
            {
                "command": str(c.get("command") or "")[:MAX_FACT_CHARS],
                "seconds": c.get("seconds"),
                "exit_code": c.get("exit_code"),
            }
            for c in setup[:MAX_SETUP_COMMANDS]
            if isinstance(c, dict)
        ]
    packages = built.get("packages")
    if isinstance(packages, list):
        b["packages"] = [str(x)[:MAX_FACT_CHARS] for x in packages[:MAX_PACKAGES]]
        b["packages_more"] = int(built.get("packages_more") or 0) + max(
            0, len(packages) - MAX_PACKAGES
        )
    return b
