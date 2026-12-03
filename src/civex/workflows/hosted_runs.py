"""Runs that a host makes itself.

A project whose host offers `features.HOSTED_RUNS` and supplies
`Project.hosted_runs` does not run a workflow in the request that asked for it:
civex hands the ask to the host and shows what the host answers. civex still
owns which records are picked and the Run buttons; the host owns who may run,
where and under what limits, and says no by raising a `ValidationError` (or
`NotAllowedError`) with the reason, which civex shows as it does any refusal.

Pure data in and out, in civex's own terms: a workflow, records, inputs, who
asked, and a run with its status and an optional address to see it at.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

__all__ = [
    "CancelsRuns",
    "HostArtifact",
    "HostChainLink",
    "HostEnvironment",
    "HostSetupCommand",
    "KeepsStepFlow",
    "host_keeps_step_flow",
    "HostFailedRecord",
    "HostRun",
    "HostWarning",
    "HostRunDetail",
    "HostStep",
    "HostedRuns",
    "RerunOptions",
    "RerunsRuns",
    "RunRequest",
    "SavingProgress",
    "TRIAL_FINISHED",
    "HostTrial",
    "HostTrialRecord",
    "TriesWorkflows",
    "TrialRequest",
    "HostSecret",
    "KeepsSecrets",
]


# The most failed records a host lists on one run.
MAX_FAILED_RECORDS = 100
# The most warnings a host lists on one run.
MAX_WARNINGS = 100
# Most lines of one step's log (and of its host notes) a run page shows.
MAX_STEP_LOG_LINES = 2000
MAX_SETUP_LOG_LINES = 200


@dataclass(frozen=True)
class RunRequest:
    """One ask to run a workflow on records."""

    workflow: str
    record_ids: tuple[str, ...]
    inputs: dict[str, Any] = field(default_factory=dict)
    # Who asked, as the project names them (`Project.actor`).
    actor: str | None = None


@dataclass(frozen=True)
class HostApproval:
    """What a run waiting for approval would get, for whoever approves it."""

    # Who caused it (started it, or made the edits that triggered it), as the
    # host names them.
    caused_by: list[str] = field(default_factory=list)
    # The secrets it would be given, by name.
    secrets: list[str] = field(default_factory=list)
    # Its internet access (`full`, a list of hosts, ...); None: none.
    network: str | None = None
    # When it lapses unapproved.
    until: datetime | None = None


@dataclass(frozen=True)
class SavingProgress:
    """How far a run's save has got while it saves: what a host is told
    (`run_job(..., on_saving=...)`, as a dict) and gives back on its run."""

    # Record changes (a record's fields set, a record made or deleted) gone
    # through so far, saved or left out, of those the save holds.
    done: int
    total: int
    # The save stage so far (`ChangeGate.save_stage`); None: not known.
    save: dict[str, Any] | None = None

    @classmethod
    def from_report(cls, report: Any) -> SavingProgress | None:
        """What `on_saving` was told, as kept by a host; None for anything else."""
        if not isinstance(report, dict):
            return None
        try:
            done, total = int(report.get("done") or 0), int(report.get("total") or 0)
        except (TypeError, ValueError):
            return None
        save = report.get("save")
        return cls(done, total, save if isinstance(save, dict) else None)


@dataclass(frozen=True)
class HostRun:
    """A run the host made, as civex shows it."""

    id: str
    workflow: str
    # pending, running, completed, failed or cancelled.
    status: str
    trigger: str = "manual"
    record_count: int = 0
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    # Where to see the run (the host's own page for it), when it has one.
    url: str | None = None
    # Progress, all optional: a host that cannot tell leaves them None and the
    # page shows the status alone. `step` is the id of the step it is on;
    # `done` and `total` count records; `steps_done` and `steps_total` count steps.
    step: str | None = None
    done: int | None = None
    total: int | None = None
    steps_done: int | None = None
    steps_total: int | None = None
    # What the run came to, as named counts (`records`: what it ran on,
    # `changed`: what it created or updated); empty until the host knows.
    counts: dict[str, int] = field(default_factory=dict)
    # How many warnings (`civex warn`) the run's steps left. A completed run
    # with some shows as "completed with warnings"; 0: none, or the host does
    # not say.
    warning_count: int = 0
    # Where a run that has not ended stands, in more detail than `status`: one
    # of `STAGES` (queued, waiting for a runner, preparing: a runner has it and
    # is setting up, running). None: the host cannot say.
    stage: str | None = None
    # Whether the person asking started this run; None: the host does not say.
    mine: bool | None = None
    # The version of the workflow it ran (its History); None: not known.
    version: int | None = None
    # How many records it did not get done so far; None: not tracked.
    failed: int | None = None
    # For a run made in chunks: how many are done, and how many there are.
    chunks_done: int | None = None
    chunks_total: int | None = None
    # Changes the workflow's `may_change` did not let it save.
    not_allowed_count: int = 0
    # A run held for review (status `review`): how many changes it holds, and
    # until when (`may_change.REVIEW_DAYS`); None otherwise.
    held_count: int | None = None
    held_until: datetime | None = None
    # A run waiting for approval to run (status `approval`): nothing of it
    # has run yet. None otherwise.
    approval: HostApproval | None = None
    # Seconds it spent saving what its steps proposed (the run's last phase);
    # None: not known.
    saving_seconds: float | None = None
    # Who started it, as the host names them; None for a run that started by
    # itself, or when the host does not say.
    started_by: str | None = None
    # What the run cost on the host's runners: minutes its steps ran, and the
    # runner class they ran on. None (or 0 minutes): not reported, not shown.
    minutes: float | None = None
    runner_class: str | None = None
    # For a run started again from another: that run's id (the page links to
    # it). None: not a rerun, or the host does not say.
    rerun_of: str | None = None
    # Since when the run has been at its `stage` (queued since it was asked
    # for, waiting since its step was queued for a runner, ...): a page counts
    # the time in the current stage from it. None: not known.
    stage_since: datetime | None = None
    # While the run saves what its steps proposed (a run of many records
    # saves once per record, or per chunk: this is the save going now). None:
    # not saving, or the host does not say.
    saving_progress: SavingProgress | None = None
    # While the host gets the first step ready (stage `gathering`): how many
    # of the run's records it has read so far, of how many. None: not known.
    preparing_done: int | None = None
    preparing_total: int | None = None
    # Whether the run sets up an environment before its steps (a step runs a
    # program), so a page shows that stage from the start.
    has_setup: bool = False


# Statuses a host may give a run beside civex's own: `approval` (waiting for
# someone to approve it before anything runs) and `not_started` (a trigger
# the host did not act on; `error` says why).
STATUS_APPROVAL = "approval"
STATUS_NOT_STARTED = "not_started"

STAGE_QUEUED = "queued"
STAGE_WAITING = "waiting_for_runner"
STAGE_GATHERING = (
    "gathering"  # the host is getting records and inputs ready for the first step
)
STAGE_NO_RUNNER = "no_runner"  # a step waits and no runner is online to take it
STAGE_PREPARING = "preparing"
STAGE_RUNNING = "running"
STAGES = (
    STAGE_QUEUED,
    STAGE_GATHERING,
    STAGE_WAITING,
    STAGE_NO_RUNNER,
    STAGE_PREPARING,
    STAGE_RUNNING,
)


@dataclass(frozen=True)
class HostStep:
    """One step of a run and how it went."""

    id: str
    # pending, running, completed, failed, cancelled or skipped. A host lists
    # every step of the workflow from the start, in order: those not reached
    # yet as pending (skipped once the run has ended without them).
    status: str
    # How long the step itself ran: not counting the wait for a runner or
    # getting its sandbox ready, which are given apart below.
    duration_seconds: float | None = None
    # How long it waited for a runner to take it, and how long the runner took
    # to get it ready (an image prepared, a sandbox started); the longest of
    # its records for a step run on many. None: the host does not say.
    waited_seconds: float | None = None
    prepared_seconds: float | None = None
    # What the step itself printed, one line each (at most `MAX_STEP_LOG_LINES`,
    # the last ones when there were more).
    log: list[str] = field(default_factory=list)
    # What its setup commands printed (`built.setup`), one line each (at most
    # `MAX_SETUP_LOG_LINES`, the last ones), apart from `log`: a page shows
    # them with the environment, before the steps.
    setup_log: list[str] = field(default_factory=list)
    # What the host did for this step, in its own words ("cache restored",
    # "warm sandbox reused", "installed requirements"), apart from `log`.
    notes: list[str] = field(default_factory=list)
    # What the step ran in, as short facts a person can read: for a container
    # `{"where": "image", "image": "python:3.12-slim", "digest":
    # "python@sha256:...", "runtime": "gVisor"}`, for the host's own tools
    # `{"where": "this machine", "os": ...}`. Empty when the host says nothing
    # (at most 20 entries, each a short string).
    environment: dict[str, str] = field(default_factory=dict)
    # How the step's environment came to be, in order, when the host can say
    # (a step on many records: the first record's, which the rest reused).
    # None: the host says nothing more than `environment`.
    built: HostEnvironment | None = None
    # The step's own name, when the workflow gives one.
    name: str | None = None
    # When the step itself began (after its wait and getting ready); a page
    # counts a running step's time from it. None: not started, or not known.
    started_at: datetime | None = None


# Bounds on what a host says about an environment.
MAX_SETUP_COMMANDS = 50
MAX_PACKAGES = 200
MAX_FACT_CHARS = 300


@dataclass(frozen=True)
class HostSetupCommand:
    """One command of a step's setup, as it ran."""

    command: str
    seconds: float | None = None
    # None: not known (the setup ran as one script and only its whole time is
    # known, or it stopped before this command).
    exit_code: int | None = None
    # The host kept this line's result from an earlier run (nothing ran now:
    # `seconds` and `exit_code` stay None).
    reused: bool = False
    # When a reused line was built, if the host knows.
    built_at: datetime | None = None


@dataclass(frozen=True)
class HostEnvironment:
    """How a step's environment was made, a part at a time: the image, its
    setup, what that installed, the cache, what the step was given and used,
    and where it ran. Each part is None (or empty) when the host does not
    know it; a page shows only what is known. Never secrets or environment
    variables."""

    # The image asked for and what it resolved to.
    image: str | None = None
    digest: str | None = None
    # True: fetched for this step; False: the runner already had it.
    image_pulled: bool | None = None
    image_seconds: float | None = None
    # The setup commands (at most `MAX_SETUP_COMMANDS`) and the whole setup's
    # time; when an environment prepared earlier was reused, when that was
    # (the commands are then the ones that made it).
    setup: list[HostSetupCommand] = field(default_factory=list)
    setup_seconds: float | None = None
    setup_reused_from: datetime | None = None
    # What the setup installed, "name==version", at most `MAX_PACKAGES`;
    # `packages_more` how many were left out.
    packages: list[str] = field(default_factory=list)
    packages_more: int = 0
    # The step's cache: restored before it (None: not asked, or not known),
    # saved after it, and a few words ("12 files, 340 KB").
    cache_restored: bool | None = None
    cache_saved: bool | None = None
    cache_detail: str | None = None
    # What the step was given and what it used at most.
    cpu: float | None = None
    memory_mb: int | None = None
    scratch_mb: int | None = None
    peak_memory_mb: float | None = None
    cpu_seconds: float | None = None
    # Of its scratch space (`scratch_mb`), how much it held at the end and at
    # most. None: not measured.
    scratch_used_mb: float | None = None
    scratch_peak_mb: float | None = None
    # Where it ran: the runner's name, the sandbox ("gVisor"), whether a
    # sandbox kept from an earlier step was reused, and the time to start it.
    runner: str | None = None
    sandbox: str | None = None
    sandbox_reused: bool | None = None
    sandbox_seconds: float | None = None


@dataclass(frozen=True)
class HostFailedRecord:
    """A record the run did not get done, and why."""

    record_id: str
    error: str


@dataclass(frozen=True)
class HostWarning:
    """One warning a step left (`civex warn`), with the record it is about."""

    message: str
    # The record it is about, when the step named one.
    record_id: str | None = None
    # The id of the step that left it.
    step: str = ""


@dataclass(frozen=True)
class RerunOptions:
    """How to run a finished run again. `only_failed`: only on the records it
    did not get done (`HostRunDetail.failed_records`). `fresh`: without anything
    the host kept from earlier runs (a cache, a warm machine)."""

    only_failed: bool = False
    fresh: bool = False
    # Who asked, as the project names them (`Project.actor`).
    actor: str | None = None


# What a host may offer to run again: `HostRunDetail.rerun_options`.
RERUN_ONLY_FAILED = "only_failed"
RERUN_FRESH = "fresh"


@dataclass(frozen=True)
class HostArtifact:
    """A file set a run's jobs kept (`workflows.artifacts`), where the host
    serves it."""

    name: str
    size: int
    # Where to download it (an address the signed-in person's browser can fetch,
    # as the host serves it), as one zip.
    url: str


@dataclass(frozen=True)
class HostChainLink:
    """A run before or after this one in a chain of workflows
    (`triggers.workflow_finished`)."""

    workflow: str
    # The run, when there is one; None: the workflow will start when this
    # run ends (it has not yet).
    run_id: str | None = None
    # As `HostRun.status`; "pending" for one that will start.
    status: str = "pending"


@dataclass(frozen=True)
class HostRunDetail:
    run: HostRun
    log: list[str] = field(default_factory=list)
    # The run's artifacts, when the host keeps them; None: it has none to show.
    artifacts: list[HostArtifact] | None = None
    # What the page may offer; each is the host's to decide (who may, and
    # whether the run is in a state that allows it).
    can_cancel: bool = False
    can_rerun: bool = False
    # Which of `RERUN_ONLY_FAILED` and `RERUN_FRESH` a rerun may ask for.
    rerun_options: tuple[str, ...] = ()
    # The steps with their status; None: the host cannot say.
    steps: list[HostStep] | None = None
    # The records the run did not get done, newest problem first, at most
    # `MAX_FAILED_RECORDS`; None: the host does not track them.
    failed_records: list[HostFailedRecord] | None = None
    # The warnings the run left, in order, at most `MAX_WARNINGS` (the run's
    # `warning_count` says how many there were in all); None: the host does not
    # keep them.
    warnings: list[HostWarning] | None = None
    # Whether the caller may see what the steps took in and gave (and the
    # records and fields the run changed), read from civex's own runs
    # (`ListsRunJobs`). A host that keeps logs from someone keeps these too.
    may_see_details: bool = False
    # Whether `POST /runs/{id}/undo` may be asked (the host's to decide, as
    # for cancel and rerun); civex still checks each change against the
    # caller's own rights.
    can_undo: bool = False
    # A host that keeps what each step took in and gave per record for a while
    # (`KeepsStepFlow`): for how many hours after the run ends, and whether it
    # still has them. None: civex's own runs say (kept with them).
    flow_hours: float | None = None
    flow_kept: bool = False
    # Whether the caller may approve or reject what a run waiting for review
    # holds (`ReviewsRuns`).
    can_review: bool = False
    # The chain this run is in: the run whose end started it, and the runs it
    # started (or the workflows that will start when it ends). None and
    # empty: it is in no chain.
    after: HostChainLink | None = None
    then: list[HostChainLink] = field(default_factory=list)


@runtime_checkable
class HostedRuns(Protocol):
    """What a host supplies as `Project.hosted_runs`."""

    def submit(self, request: RunRequest) -> HostRun:
        """Start the run. Raise `ValidationError`/`NotAllowedError` to refuse."""
        ...

    def list_runs(self, workflow: str | None, limit: int) -> list[HostRun]:
        """The project's runs, newest first."""
        ...

    def get_run(self, run_id: str) -> HostRunDetail | None:
        """One run with its log lines; None when there is no such run. `run_id`
        is the host's own id for the run, or the id of a civex run (job) the
        host made for it: that is how a record's "runs that changed this
        record" reach the host's page."""
        ...


@runtime_checkable
class CountsRunsByVersion(Protocol):
    """What a host adds to `HostedRuns` so a workflow's History can say how
    many runs used each version."""

    def runs_by_version(self, workflow: str) -> dict[int, int]:
        """`{version: runs}` of `workflow`'s runs that recorded a version."""
        ...


@dataclass
class HostRuleChoice:
    """Something a rule can name: a group of people the host keeps."""

    id: str
    name: str
    # How many people it holds, when the host says.
    count: int | None = None


@dataclass
class HostRule:
    """One of a workflow's rules on the host, such as who may run it: what it
    is called, a line on what choosing nothing means, and what is chosen."""

    key: str
    label: str
    help: str
    chosen: list[str] = field(default_factory=list)


@dataclass
class HostWorkflowRules:
    rules: list[HostRule]
    choices: list[HostRuleChoice]
    # Where the person manages the choices (the host's own page).
    manage_url: str | None = None
    can_edit: bool = False


@runtime_checkable
class SetsWorkflowRules(Protocol):
    """What a host adds to `HostedRuns` so a workflow's Settings can show and
    change the host's rules for it (who may run it, whose runs wait for
    approval): civex draws them, the host decides what they mean."""

    def workflow_rules(self, workflow: str) -> HostWorkflowRules:
        """Raise `NotAllowedError` when the person may not see them."""
        ...

    def set_workflow_rules(
        self, workflow: str, chosen: dict[str, list[str]]
    ) -> HostWorkflowRules:
        """Set each named rule to the chosen ids. Raise `NotAllowedError` or
        `ValidationError` to refuse."""
        ...


@runtime_checkable
class ListsRunJobs(Protocol):
    """What a host adds to `HostedRuns` so the run page can show a run's steps,
    what each gave and what it changed from civex's own runs (jobs): the host
    makes one civex run per record (or chunk) of each of its runs."""

    def jobs_of(self, run_id: str) -> list[str] | None:
        """The ids of the civex runs the host made for `run_id`, in the order
        it made them (None: no such run, or the host cannot say)."""
        ...


@runtime_checkable
class KeepsStepFlow(Protocol):
    """What a host adds to `HostedRuns` when it keeps what each step of a run
    took in and gave per record itself, for a while (`HostRunDetail.flow_hours`):
    the page then reads it here, not from civex's own runs. A host builds what
    it keeps with `civex.workflows.host.step_flow`."""

    def step_flow(
        self, run_id: str, step_id: str, record_id: str | None
    ) -> dict[str, Any] | None:
        """One step on one record (None: a failed one, else the first), as
        `step_flow` gave it; None when it is not kept (any more)."""
        ...


def host_keeps_step_flow(project: Any) -> bool:
    """Whether the project's host keeps what each step took in and gave itself
    (`Project.keeps_step_flow`, or a `hosted_runs` that is a `KeepsStepFlow`):
    then civex keeps none of it in its runs."""
    return bool(getattr(project, "keeps_step_flow", False)) or isinstance(
        getattr(project, "hosted_runs", None), KeepsStepFlow
    )


@runtime_checkable
class CancelsRuns(Protocol):
    """What a host adds to `HostedRuns` to let the page stop a run."""

    def cancel(self, run_id: str) -> HostRun:
        """Stop the run (a finished one is returned as it is). Raise
        `NotAllowedError` to refuse."""
        ...


@runtime_checkable
class RerunsRuns(Protocol):
    """What a host adds to `HostedRuns` to let the page run a run again."""

    def rerun(self, run_id: str, options: RerunOptions) -> HostRun:
        """A new run like `run_id`, as `options` ask. Raise
        `ValidationError`/`NotAllowedError` to refuse."""
        ...


@runtime_checkable
class StopsWorkflows(Protocol):
    """What a host adds to `HostedRuns` when it stops starting a workflow by
    itself (say, after several failed runs in a row): the list says so, and
    someone can let it start again."""

    def stopped(self) -> dict[str, str]:
        """The workflows the host has stopped starting by themselves, by name,
        each with why in a few words ("Stopped after 5 failures")."""
        ...

    def start_again(self, workflow: str) -> None:
        """Let `workflow` start by itself again. Raise `NotAllowedError` to
        refuse."""
        ...


# What a trial's `HostRun.status` is once it has an answer to give.
TRIAL_FINISHED = ("completed", "failed", "cancelled")


@dataclass(frozen=True)
class TrialRequest:
    """One ask to try a workflow, as the editor has it on screen, on records:
    the host runs it as it would a real run and keeps and applies nothing."""

    # The workflow's name, and its YAML as on screen (saved or not).
    workflow: str
    content: str
    record_ids: tuple[str, ...]
    # Step scripts being edited and not saved yet ({path under _civex: text}).
    scripts: dict[str, str] = field(default_factory=dict)
    inputs: dict[str, Any] = field(default_factory=dict)
    # Who asked, as the project names them (`Project.actor`).
    actor: str | None = None
    # Run only this step (and the steps it needs that have no kept outputs):
    # "run this step". `civex.workflows.host.try_for_host(only_step=...)` does it.
    only_step: str | None = None
    # Try it on a record made up for the trial instead of `record_ids`
    # ({id, collection, schema_name, data, parent_record_id}): created inside
    # the trial's rolled-back transaction, so it is never kept. A host keeps
    # it no longer than the trial's other text.
    # `civex.workflows.host.try_for_host(made_up=...)` does it.
    made_up: dict[str, Any] | None = None


@dataclass(frozen=True)
class HostTrialRecord:
    """What a trial came to on one record. The fields are those of
    `civex.workflows.trial.TrialResult.to_dict()`: `steps` as a run records
    them, `changes` (each record it would create, change or delete, with the
    values before and after), `would_start` (runs its saves would start, by
    workflow) and `error`/`log`. `problem` is set instead when the host could
    not try it on this record.

    What the page shows beyond that, all optional: each step's `outputs` may
    carry `log` (lines it printed), `warnings` ({level warn|fail, message,
    record}: `civex warn`/`civex fail`) and `environment` (what it ran in), as
    in a run's steps; each change may carry `previews` ({sha256 of a file it
    stores: {kind: "text", text} or {kind: "image", data_url}}, small files
    only; civex drops any that are too large or not text/raster images) and
    `more_fields`; `more_changes` counts records it left out of `changes`. A file
    a change adds or replaces is read from its field's value (`filename`,
    `size`, `sha256`), so the host fills nothing else for it. civex itself
    keeps at most 50 changes of 100 values each, whatever the host sends."""

    record_id: str
    name: str | None = None
    ok: bool = True
    steps: list[dict[str, Any]] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    would_start: dict[str, int] = field(default_factory=dict)
    error: dict[str, Any] | None = None
    log: str | None = None
    problem: str | None = None
    more_changes: int = 0
    # `TrialResult.unapplied`: the changes are pending, no Apply ran after them.
    unapplied: bool = False
    # The record was made up for the trial (`TrialRequest.made_up`).
    made_up: bool = False
    # `TrialResult.not_allowed` / `.wanted`: what `may_change` would refuse,
    # and what the trial wanted to change.
    not_allowed: list[dict[str, Any]] = field(default_factory=list)
    wanted: list[dict[str, Any]] = field(default_factory=list)
    # `TrialResult.save`: the save stage a run would have (`ChangeGate.save_stage`).
    save: dict[str, Any] | None = None


@dataclass(frozen=True)
class HostTrial:
    """A trial: its run (pending, running, completed, failed or cancelled;
    `run.error` says why it failed as a whole, e.g. it took too long) and the
    records it has an answer for, in the order asked."""

    run: HostRun
    records: list[HostTrialRecord] = field(default_factory=list)
    # The record being tried now and its steps as they go, optional:
    # `{record_id, steps}`, `steps` as `try_for_host`'s `on_step` gives them
    # (`civex.workflows.live`), where the host may say more of a step its runner
    # has: `queued` (no runner has taken it), `preparing` (its environment is
    # being made), the last lines of its log. civex holds it to fixed limits.
    live: dict[str, Any] | None = None


@runtime_checkable
class ReviewsRuns(Protocol):
    """What a host adds to `HostedRuns` for workflows with `review: true`: a
    run of one ends `review`, its changes held in civex's own runs of it
    (`jobs_of`), which `/runs/{id}/changes` shows. The host saves them with
    `civex.workflows.host.approve_held` (each change checked again against the
    workflow and the permissions of the project it passes) or drops them with
    `reject_held`, and lets them lapse with `expire_held`."""

    def approve(self, run_id: str) -> HostRun:
        """Save what the run holds. Raise `NotAllowedError`/`ValidationError`
        to refuse."""
        ...

    def reject(self, run_id: str) -> HostRun:
        """Drop what the run holds. Raise as `approve` does."""
        ...


@runtime_checkable
class ListsReviews(Protocol):
    """What a host adds to `ReviewsRuns` so a linked computer can review too:
    the runs of this project waiting for the person asking (runs waiting for
    approval to run, and runs holding changes for review) that they may
    approve. `approve`/`reject` decide them."""

    def reviews(self) -> list[HostRun]: ...


@runtime_checkable
class TriesWorkflows(Protocol):
    """What a host adds to `HostedRuns` to let the editor's Try run on its
    runner. A trial is not a run: it is not listed with them, applies nothing,
    keeps no artifacts and saves no cache, and the host limits how long it may
    take."""

    def start_trial(self, request: TrialRequest) -> HostRun:
        """Start the trial and answer at once; civex polls `get_trial`. Raise
        `ValidationError`/`NotAllowedError` to refuse."""
        ...

    def get_trial(self, trial_id: str) -> HostTrial | None:
        """The trial as it stands; None when there is no such trial. Raise
        `NotAllowedError` when the caller may not see it."""
        ...

    def cancel_trial(self, trial_id: str) -> None:
        """Stop a trial nobody is waiting for any more (a finished one is left
        as it is). Raise `NotAllowedError` to refuse."""
        ...


@dataclass
class HostSecret:
    """A secret value the host holds for this project's workflows: its name
    and when it was last set. Never the value."""

    name: str
    updated_at: str | None = None


@runtime_checkable
class KeepsSecrets(Protocol):
    """What a host adds to `HostedRuns` so the editor sets secret values where
    they are used: the host keeps them, gives each run only the ones its
    workflow names (`permissions.secrets`), and never shows one again. Whoever
    may edit workflows may set and remove them (civex checks that first)."""

    def secrets(self) -> list[HostSecret]:
        """The secrets that have a value, by name."""
        ...

    def set_secret(self, name: str, value: str) -> None:
        """Set or replace one. Raise `ValidationError` to refuse the value,
        `NotAllowedError` the caller."""
        ...

    def delete_secret(self, name: str) -> bool:
        """Remove one; False when there was none."""
        ...
