"""What a host (a service running workflows for many projects) imports.

One module, so a host never reaches into civex's internals:

- `run_pending(project, workflows=, place="server")`: run a project's waiting runs.
- `list_definitions(project_or_texts)`: the workflows of a project, summarised,
  each with a stable hash.
- `match_triggers(project, definitions, after, through=)`: which workflows a
  range of the project's feed starts, and on which records.
- `next_fire(cron, after)`: when a schedule next comes due.
- `passing(project, definition, record_ids)`: which records a workflow's
  `triggers.where` lets it start on by itself. Every automatic start is held
  to it (`match_triggers` and `enqueue_scheduled` already are); a host calls
  it for the followers it starts (`triggers.workflow_finished`). A run started
  by hand is not held to it.
- `enqueue`-side helpers live on `AppContext.job_svc` (`enqueue_run`,
  `enqueue_scheduled`).
- `Project.hosted_runs` (`HostedRuns`): where a host makes the runs itself
  (starts them, lists them, shows one); offered with `features.HOSTED_RUNS`.
- `ReviewsRuns` (`Project.hosted_runs` too): runs of a workflow with `review:
  true` end `review`, holding their changes in civex's own runs of them;
  `approve_held(project, job_ids, workflows)` saves them (checked again
  against `may_change` and `project.permissions`), `reject_held(project,
  job_ids)` drops them, `expire_held(project)` lets those older than
  `REVIEW_DAYS` lapse. What a run's `may_change` refused is on each civex run
  (`WorkflowJobDTO.saving`: `not_allowed`, `not_allowed_count`, and while held
  `held_count`, `held_until`).
- `KeepsSecrets` (`Project.hosted_runs` too): where the editor sets the
  values of a workflow's secrets; the host keeps them and never shows one.
- `TriesWorkflows` (`Project.hosted_runs` too): where the editor's Try runs on
  the host's runner. `try_for_host(project, content, record_ids, ...)` is what
  the host's worker calls: civex's own trial (rolled back, nothing kept) with
  `project.step_runner` running the program steps, answered per record as
  `HostTrialRecord`.
- `step_flow(step_executions, mask=)`: what each step of a finished civex run
  took in and gave on its record, cut small (files by name, size and type), for
  a host that keeps it a while and answers `KeepsStepFlow` from it. `mask`
  sees every text, key and number (as its JSON text) before it is cut. Such a
  host sets `Project.keeps_step_flow` where it runs workflows: civex's runs
  then keep no step inputs or outputs (only how many, for the page's step
  cards), and the runs `run_pending`/`run_job` return carry them as they ran.
- `HostStep.built` (`HostEnvironment`): how a step's environment was made
  (image, setup commands, packages, cache, resources, runner), when the host
  can say; the page shows it in order.
- `sdk_files()`: the `civex` step command as `{path: bytes}`, for a host to
  stage into a sandbox and put `bin/` on `PATH`.
- Artifacts (`workflows.artifacts`): a runner leaves a job's under
  `work/artifacts/<name>/`; `keep_artifacts(produced, store)` checks them and
  keeps each as `<name>/manifest.json` + `<name>/files/...` in `store`
  (`ARTIFACT_MANIFEST`, `ARTIFACT_FILES`), `list_artifacts(store)` reads the
  manifests back, and `HostRunDetail.artifacts` shows them on the run's page.
  What a run keeps, where and for how long is the host's.
- Live lookups for a step (`civex records find`, and `records get` and
  `file get` of a record that isn't one of the step's own; `workflows.step_find`): when
  the workflow's `needs.capabilities` lists `find_records` (or `read`), the
  request carries `context["find"]`. A runner of a host's own then calls
  `find_wanted(request)` and, around the process it starts,
  `serve_find(request, socket_path, run)`: civex serves the unix socket at
  `socket_path` (a private folder, a short path) on the calling thread, which
  must be the one that owns the run's context, while `run()` executes the step
  on another, and returns what `run()` returns. The runner puts the socket
  where the step can reach it (a bind mount, a relay) and names that path
  `CIVEX_SOCKET` in the step's environment. Answers carry the run's own
  permissions; no network port is opened. A step with no such environment
  variable gets a clear error from the command. Every answer is one request
  and one answer of at most `MAX_RESPONSE_BYTES` (a file comes in pieces of
  `FILE_CHUNK` bytes, each its own request: a JSON line, then raw bytes), so a
  relay that carries each answer whole in one buffer is enough; it must carry
  bytes unchanged. A file is fetched into the step's temporary folder: point
  `TMPDIR` at disk, not memory.
- The step command also reads `CIVEX_SCHEMAS` and `CIVEX_COLLECTIONS` (staged
  by civex in `in/_schemas.json` and `in/_collections.json`: set them when the
  files exist, as for `CIVEX_RECORDS`), and a step may delete the records it was
  given (`{"delete": [id]}`, applied by civex after the step when the
  workflow's `needs.capabilities` lists `delete`).
- `Project.step_runner` (`civex.project.Project`): who runs program steps; the
  `StepRunner` protocol is re-exported here. A host runs program steps only
  through a runner it supplies.

Where a host's definitions live: workflows published to the project's library
(`library_svc`, kept as text in the project's own database and so carried with
it), read by `list_definitions`. A host that keeps them elsewhere passes
`{name: yaml text}` instead.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from civex.workflows.definition import (
    MAX_RUN_RECORDS,
    WorkflowDef,
    can_run_in,
    effective_run,
    first_problem,
    parse_workflow,
)
from civex.workflows.hosted_runs import (
    MAX_FAILED_RECORDS,
    MAX_STEP_LOG_LINES,
    MAX_WARNINGS,
    RERUN_FRESH,
    RERUN_ONLY_FAILED,
    STAGE_GATHERING,
    STAGE_NO_RUNNER,
    STAGE_PREPARING,
    STAGE_QUEUED,
    STAGE_RUNNING,
    STAGE_WAITING,
    STATUS_APPROVAL,
    STATUS_NOT_STARTED,
    CancelsRuns,
    HostApproval,
    HostArtifact,
    HostChainLink,
    HostRule,
    HostRuleChoice,
    HostWorkflowRules,
    SetsWorkflowRules,
    HostEnvironment,
    HostedRuns,
    HostFailedRecord,
    HostRun,
    HostRunDetail,
    HostStep,
    HostTrial,
    HostTrialRecord,
    HostSetupCommand,
    HostWarning,
    KeepsStepFlow,
    ListsReviews,
    RerunOptions,
    SavingProgress,
    RerunsRuns,
    ReviewsRuns,
    RunRequest,
    TriesWorkflows,
    HostSecret,
    KeepsSecrets,
    TrialRequest,
    TRIAL_FINISHED,
)
from civex.workflows.step_flow import step_flow
from civex.workflows.artifacts import (
    keep as keep_artifacts,
    list_artifacts,
)
from civex.workflows.may_change import REVIEW_DAYS, parse_rules, save_actions
from civex.workflows.review import (
    approve_for_host as approve_held,
    expire_for_host as expire_held,
    reject_for_host as reject_held,
)
from civex.workflows.run import run_job, run_pending
from civex.workflows.schedule import parse_cron
from civex.workflows.selection import (
    MAX_RUN_MANY_RECORDS,
    count_matching,
    matching_record_ids,
    regroup,
)
from civex.workflows.step_contract import StepRunner
from civex.workflows.step_cli import (
    ARTIFACT_FILES,
    ARTIFACT_MANIFEST,
    valid_artifact_name,
)
from civex.workflows.step_find import serve_find, wanted as find_wanted
from civex.workflows.step_runner import env_name
from civex.workflows.step_sdk import sdk_files

if TYPE_CHECKING:
    from civex.project import Project

__all__ = [
    "env_name",
    "save_capabilities",
    "ARTIFACT_FILES",
    "ARTIFACT_MANIFEST",
    "MAX_FAILED_RECORDS",
    "MAX_STEP_LOG_LINES",
    "MAX_WARNINGS",
    "MAX_RUN_MANY_RECORDS",
    "MAX_RUN_RECORDS",
    "RERUN_FRESH",
    "REVIEW_DAYS",
    "ReviewsRuns",
    "approve_held",
    "expire_held",
    "reject_held",
    "RERUN_ONLY_FAILED",
    "STAGE_GATHERING",
    "STAGE_NO_RUNNER",
    "STAGE_PREPARING",
    "STAGE_QUEUED",
    "STAGE_RUNNING",
    "STAGE_WAITING",
    "STATUS_APPROVAL",
    "STATUS_NOT_STARTED",
    "CancelsRuns",
    "Definition",
    "HostApproval",
    "HostRule",
    "HostRuleChoice",
    "HostWorkflowRules",
    "SetsWorkflowRules",
    "HostArtifact",
    "HostChainLink",
    "HostEnvironment",
    "HostFailedRecord",
    "HostRun",
    "HostRunDetail",
    "HostStep",
    "HostTrial",
    "HostTrialRecord",
    "HostSetupCommand",
    "HostWarning",
    "HostedRuns",
    "KeepsStepFlow",
    "ListsReviews",
    "RerunOptions",
    "SavingProgress",
    "RerunsRuns",
    "RunRequest",
    "StepRunner",
    "TRIAL_FINISHED",
    "TriesWorkflows",
    "HostSecret",
    "KeepsSecrets",
    "TrialRequest",
    "count_matching",
    "matching_record_ids",
    "regroup",
    "TriggerMatch",
    "TriggerScan",
    "try_for_host",
    "list_definitions",
    "match_triggers",
    "passing",
    "feed_head",
    "keep_artifacts",
    "list_artifacts",
    "next_fire",
    "find_wanted",
    "run_job",
    "run_pending",
    "serve_find",
    "sdk_files",
    "step_flow",
    "valid_artifact_name",
]

#: Most record ids kept for one workflow in one scan; `TriggerMatch.truncated`
#: says when more matched.
MAX_IDS_PER_MATCH = 10_000


@dataclass
class Definition:
    name: str
    sha256: str  # of the definition's text: changes when and only when it does
    workflow: WorkflowDef
    version: int | None = None
    schedule: str | None = None  # the cron expression
    batch: bool = False
    needs: dict[str, Any] = field(default_factory=dict)
    steps: list[dict[str, Any]] = field(default_factory=list)
    image: str | None = None  # the hub setup's image
    #: What a host prepares before the steps run:
    #: `{"hub": {"image", "commands"}}` (empty when it has none).
    setup: dict[str, Any] = field(default_factory=dict)
    #: Where this version can run: "hub" and/or "computers".
    places: list[str] = field(default_factory=list)
    #: What its runs are allowed (`definition.Permissions`), as a dict:
    #: `data`, `review`, `network` ({setup: [sites], steps: none | any | [sites]}),
    #: `secrets`, `computer`.
    permissions: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "sha256": self.sha256,
            "version": self.version,
            "schedule": self.schedule,
            "batch": self.batch,
            "needs": self.needs,
            "steps": self.steps,
            "image": self.image,
            "setup": self.setup,
            "places": self.places,
            "permissions": self.permissions,
        }


def _summary(
    name: str,
    text: str,
    version: int | None,
) -> Definition:
    wf = parse_workflow(text)
    schedule = wf.triggers.schedule if wf.triggers else None
    steps: list[dict[str, Any]] = []
    for s in wf.steps:
        if s.run is None:
            steps.append({"id": s.id, "kind": "plugin", "plugin": s.plugin})
            continue
        r = effective_run(wf, s.run)
        steps.append(
            {
                "id": s.id,
                "kind": "shell",
                "image": r.image,
                "setup": r.setup,
                "setup_hash": r.setup_hash(),
                "files": r.files,
            }
        )
    return Definition(
        name=wf.name or name,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        workflow=wf,
        version=version,
        schedule=schedule.cron if schedule else None,
        batch=wf.batch,
        needs=wf.needs.model_dump(),
        steps=steps,
        image=wf.hub_setup.image if wf.hub_setup else None,
        setup=(wf.setup.model_dump(exclude_none=True) if wf.setup else {}),
        places=wf.places,
        permissions=wf.permissions.model_dump(),
    )


def save_capabilities(d: Definition) -> list[str] | None:
    """What whoever saves `d`'s runs needs: its `needs.capabilities` (what its
    steps may ask while running) plus the actions saving what its
    `permissions.data` allows takes (`update` needs `write_records`). None
    when it declares no capabilities (nothing is narrowed)."""
    caps = (d.needs or {}).get("capabilities")
    if caps is None:
        return None
    rules = parse_rules((d.permissions or {}).get("data") or [])
    return sorted(set(caps) | save_actions(rules))


def list_definitions(
    source: Project | Mapping[str, str],
) -> tuple[list[Definition], dict[str, str]]:
    """`(definitions, problems)`: every workflow of `source` (a `Project`, whose
    library is read, or `{name: yaml text}`), and `{name: why}` for those that
    don't parse or a newer civex is needed for."""
    items: list[tuple[str, str, int | None]] = []
    if isinstance(source, Mapping):
        items = [(n, t, None) for n, t in source.items()]
    else:
        from civex.context import build_context
        from civex.domain.library import WORKFLOW

        ctx = build_context(source, read_only=True)
        try:
            for it in ctx.library_svc.listing():
                if it.kind == WORKFLOW:
                    # The version that runs, on or off as chosen here.
                    got = ctx.library_svc.running_text(it.name)
                    if got is not None:
                        items.append((it.name, got[0], got[1]))
        finally:
            ctx.close()
    found: list[Definition] = []
    problems: dict[str, str] = {}
    for name, text, version in sorted(items):
        try:
            found.append(_summary(name, text, version))
        except Exception as e:  # reported, never fatal to the others
            problems[name] = first_problem(e)
    return found, problems


@dataclass
class TriggerMatch:
    workflow: str
    event: str  # record_created | record_updated
    record_ids: list[str] = field(default_factory=list)
    truncated: bool = False
    # Who made the entries that matched, as (actor, device_id) pairs: the
    # device the authority stamped (never what a device claims), else the
    # actor the server itself wrote as. A host decides from these whom a run
    # is caused by (who may run it, whether it waits for approval).
    causes: set[tuple[str | None, str | None]] = field(default_factory=set)
    _seen: set[str] = field(default_factory=set, repr=False)


@dataclass
class TriggerScan:
    matches: list[TriggerMatch]
    through: int  # the last feed number looked at: continue from here
    more: bool  # the range wasn't finished (`max_entries` reached)


def _handled_by(entry: Any) -> set[str]:
    """The workflows that already ran on this change where it was made. A run
    on a computer marks the changes it ran on with its (workflow, version)
    pairs; the host runs every switched-on workflow not in that list, so a
    chain still continues here (A ran there and wrote; B, off there, runs
    here). Read from the entry's batch as `handled`; until the sync carries
    it, nothing is marked."""
    batch = getattr(entry, "batch", None)
    pairs = getattr(batch, "handled", None) or ()
    return {str(p[0] if isinstance(p, (list, tuple)) else p) for p in pairs}


def match_triggers(
    project: Project,
    definitions: Iterable[Definition],
    after: int,
    through: int | None = None,
    *,
    max_entries: int = 5000,
    place: str = "server",
    ignore_actors: Iterable[str] = (),
) -> TriggerScan:
    """Which workflows the project's feed entries numbered `after` < n <=
    `through` (to the head when None) start, and on which records. Reads the
    feed in pages and the schema names once, so it costs queries per page, not
    per record; stops after `max_entries` entries (`more` says so; call again
    from `through`). Only enabled workflows that run in `place`. Entries made
    by an actor in `ignore_actors` (the host's own bot) are skipped, so a run's
    writes don't start itself again, and the undo of a run does not start that
    run's workflow."""
    from civex.context import build_context
    from civex.services.audit_service import undo_ref

    ignored = set(ignore_actors)
    wfs = [d.workflow for d in definitions if can_run_in(d.workflow, place)]
    wfs = [w for w in wfs if w.enabled and w.triggers]
    matches: dict[tuple[str, str], TriggerMatch] = {}
    ctx = build_context(project, read_only=True)
    last = after
    seen = 0
    more = False
    try:
        schemas = ctx.schema_svc.list_all()
        names = {str(s.id): s.name for s in schemas}
        # Records keep values under field ids; a trigger names fields.
        field_names = {str(f.id): f.name for s in schemas for f in s.fields}
        reached = False  # past `through`: the range is done
        while seen < max_entries:
            page = ctx.authority_svc.feed(last, min(500, max_entries - seen))
            for e in page.entries:
                seq = e.hub_seq or last
                if through is not None and seq > through:
                    reached = True
                    break
                last = seq
                seen += 1
                if e.entity_type == "record" and e.actor not in ignored:
                    # The undo of a run does not start that run's workflow again.
                    undone = (
                        e.batch.ref
                        if e.batch is not None and e.batch.kind == "undo"
                        else None
                    )
                    done = _handled_by(e)
                    _match_entry(
                        e,
                        names,
                        field_names,
                        [
                            w
                            for w in wfs
                            if w.name not in done
                            and (not undone or undo_ref(w.name) != undone)
                        ],
                        matches,
                    )
            if not page.entries and page.through and page.through > last:
                last = page.through  # a hidden stretch was looked past
            if reached or not page.more:
                break
        else:
            more = True
        # Held to each workflow's `triggers.where`: one query per workflow
        # (in chunks), not one per record.
        by_name = {w.name: w for w in wfs}
        for m in matches.values():
            wf = by_name[m.workflow]
            if wf.triggers is not None and wf.triggers.where is not None:
                m.record_ids = ctx.job_svc._passes(wf, m.record_ids)
    finally:
        ctx.close()
    return TriggerScan([m for m in matches.values() if m.record_ids], last, more)


def _match_entry(
    e: Any,
    names: dict[str, str],
    field_names: dict[str, str],
    wfs: list[WorkflowDef],
    out: dict[tuple[str, str], TriggerMatch],
) -> None:
    if e.action not in ("create", "update") or not e.new_data:
        return
    schema = names.get(str(e.new_data.get("schema_id")))
    if schema is None:
        return
    new = e.new_data.get("data") or {}
    old = (e.old_data or {}).get("data") or {}
    if e.action == "create":
        keys = {k for k, v in new.items() if v not in (None, "")}
    elif e.delta is not None:  # an edit travels as what changed: "data.<field id>"
        keys = {k[5:] for k in e.delta if k.startswith("data.")}
    else:
        keys = {k for k in {*new, *old} if new.get(k) != old.get(k)}
    changed = {field_names.get(k, k) for k in keys}
    if e.action == "create":
        events = [("record_created", None), ("record_updated", changed)]
    else:
        events = [("record_updated", changed)] if changed else []
    for wf in wfs:
        assert wf.triggers is not None
        for event, fields in events:
            trig = getattr(wf.triggers, event, None)
            if trig is None or trig.schema_name != schema:
                continue
            if fields is not None:
                if not fields:
                    continue
                if trig.fields and not (set(trig.fields) & fields):
                    continue
            m = out.setdefault((wf.name, event), TriggerMatch(wf.name, event))
            device = getattr(e, "device_id", None)
            m.causes.add((None if device else e.actor, device or None))
            rid = str(e.entity_id)
            if rid in m._seen:
                continue
            m._seen.add(rid)
            if len(m.record_ids) >= MAX_IDS_PER_MATCH:
                m.truncated = True
            else:
                m.record_ids.append(rid)


def passing(
    project: Project,
    definition: Definition | WorkflowDef,
    record_ids: list[str],
) -> list[str]:
    """The ids among `record_ids` whose records satisfy the workflow's
    `triggers.where`, in the order given; all of them, unchanged, when it has
    none (nothing is read then). A host calls it for every automatic start it
    makes itself (a finished workflow's followers; `match_triggers` and
    `enqueue_scheduled` already apply it), never for a run started by hand.
    Raises `ValidationError` when the filter can't be run (a field renamed)."""
    wf = definition.workflow if isinstance(definition, Definition) else definition
    where = wf.triggers.where if wf.triggers else None
    if not record_ids or (where is None and wf.record_schema is None):
        return list(record_ids)
    from civex.context import build_context

    ctx = build_context(project, read_only=True)
    try:
        return ctx.job_svc.passing(wf, list(record_ids), same_kind=True)
    finally:
        ctx.close()


def feed_head(project: Project) -> int:
    """The project's change-feed head: the number of the newest entry, in one
    cheap read (no paging), for a host to start its trigger cursor from."""
    from civex.context import build_context

    ctx = build_context(project)
    try:
        head = int(ctx.authority_svc.head())
        ctx.commit()  # (numbering the project's own changes, when there were any)
        return head
    finally:
        ctx.close()


def next_fire(cron: str, after: datetime) -> datetime:
    """The first minute strictly after `after` (UTC) that the cron expression
    names; ValueError for an expression that is wrong or never comes due."""
    return parse_cron(cron).next_after(after)


def _live_for(
    on_step: Callable[[str, list[dict[str, Any]]], None] | None, record_id: str
) -> Any:
    """The steps of one record's test, each change told to the host."""
    from civex.workflows.live import LiveSteps

    if on_step is None:
        return None
    tell = on_step

    def changed(steps: list[dict[str, Any]]) -> None:
        tell(record_id, steps)

    return LiveSteps(changed)


def try_for_host(
    project: Project,
    content: str,
    record_ids: Iterable[str],
    *,
    inputs: dict[str, Any] | None = None,
    scripts: Mapping[str, str] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_record: Callable[[HostTrialRecord], None] | None = None,
    only_step: str | None = None,
    made_up: Mapping[str, Any] | None = None,
    on_step: Callable[[str, list[dict[str, Any]]], None] | None = None,
) -> list[HostTrialRecord]:
    """Try the workflow `content` (as on screen, saved or not) on each record,
    one after the other, as `POST /workflows/try` does on a machine: it runs as
    a real run would, program steps through `project.step_runner`, inside a
    transaction that is always rolled back, and each answer says what it would
    have done. A record it can't run on is answered with `problem`. `should_stop`
    is asked before each record and each step; once it says yes the records
    not yet tried are left out. `on_record` is told each answer as it comes.
    `only_step` runs just that step (`try_workflow`). `made_up` (`TrialRequest.
    made_up`) is a record made up for the trial: it is created first, in the
    same rolled-back transaction, whatever the workflow may do (the person who
    asked for it was checked then), and tried on in place of `record_ids`.
    `on_step(record_id, steps)` is told the steps of the record being tried
    each time one of them starts or ends (`civex.workflows.live`: `{id, state,
    started, seconds, log}`, `started` on this process's clock): a host keeps
    the latest as `HostTrial.live` while the trial runs. It is told no log
    lines; the host has its runner's.
    Raises `WorkflowValidationError` when `content` does not pass its checks."""
    from civex.context import build_context
    from civex.domain.exceptions import (
        NotFoundError,
        ValidationError,
    )
    from civex.workflows.trial import try_workflow

    stop = should_stop or (lambda: False)
    answers: list[HostTrialRecord] = []

    def answer(item: HostTrialRecord) -> None:
        answers.append(item)
        if on_record is not None:
            on_record(item)

    ctx = build_context(project)
    try:
        wf_def = ctx.workflow_svc.check(content)
        if made_up is not None:
            record_ids = [str(made_up["id"])]
        for record_id in record_ids:
            if stop():
                break
            try:
                if made_up is not None:
                    # The person who asked was checked then (`may_make_up`): the
                    # record is theirs, not the workflow's, so a workflow that
                    # only reads is tested on one too.
                    ctx.record_svc.add_made_up(
                        str(made_up["collection"]),
                        str(made_up["schema_name"]),
                        dict(made_up.get("data") or {}),
                        parent_record_id=made_up.get("parent_record_id"),
                        record_id=uuid.UUID(str(made_up["id"])),
                    )
                result = try_workflow(
                    ctx,
                    wf_def,
                    record_id,
                    inputs,
                    dict(scripts or {}),
                    should_stop,
                    only_step,
                    wrote=made_up is not None,
                    live=_live_for(on_step, record_id),
                )
                name = ctx.record_svc.get(record_id).natural_name
            except (ValidationError, NotFoundError) as e:
                answer(
                    HostTrialRecord(
                        record_id=record_id,
                        ok=False,
                        problem=str(e),
                        made_up=made_up is not None,
                    )
                )
                continue
            finally:
                ctx.rollback()
            got = result.to_dict()
            answer(
                HostTrialRecord(
                    record_id=record_id,
                    name=name,
                    ok=got["ok"],
                    steps=got["steps"],
                    changes=got["changes"],
                    more_changes=got["more_changes"],
                    unapplied=got["unapplied"],
                    would_start=got["would_start"],
                    error=got["error"],
                    log=got["log"],
                    made_up=made_up is not None,
                    not_allowed=got["not_allowed"],
                    wanted=got["wanted"],
                    save=got["save"],
                )
            )
    finally:
        ctx.rollback()
        ctx.close()
    return answers
