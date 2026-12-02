from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from collections.abc import Callable
from typing import Any

from civex.config import ConfigStore
from civex.domain.dtos import ErrorEnvelope, RecordDTO, WorkflowJobDTO
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.filters import FilterNode
from civex.domain.run_filters import parse_run_filter
from civex.repositories.protocols import WorkflowJobRepository
from civex.workflows.definition import (
    MAX_RUN_RECORDS,
    WorkflowDef,
    load_workflow,
    record_kind,
)
from civex.workflows.progress import RUNS

log = logging.getLogger(__name__)

MAX_JOB_DEPTH = 10

PAUSED_MESSAGE = (
    "Automation is paused, so nothing new will run. Resume it to run workflows."
)
STOPPED_REASON = "Stopped by the user."

# How much of a changed value a run keeps, and how many changed fields: enough
# to see what happened and to spot a value that "changed" to itself, without a
# file's contents or a long list being copied onto every run.
_VALUE_CHARS = 120
_MAX_CHANGES = 25

#: How many record ids one `passing` query asks about.
_PASSING_CHUNK = 500

#: The trigger of a run another workflow's finishing started.
WORKFLOW_FINISHED = "workflow_finished"


def _job_records(job: WorkflowJobDTO) -> list[uuid.UUID]:
    """Every record a run was about: its anchor, then the rest it held."""
    ids: list[uuid.UUID] = [job.record_id] if job.record_id is not None else []
    for raw in (job.trigger_detail or {}).get("record_ids") or []:
        try:
            rid = uuid.UUID(str(raw))
        except ValueError:
            continue
        if rid not in ids:
            ids.append(rid)
    return ids


def follower_records(job: WorkflowJobDTO) -> list[uuid.UUID]:
    """The records a workflow that follows `job`'s starts on: those the run was
    about, then those it created or updated (deleted ones are left out). Which
    of them suit the follower (its kind, its `where`) is `passing(...,
    same_kind=True)`'s to decide."""
    ids = _job_records(job)
    for a in job.affected_records or []:
        if not isinstance(a, dict) or a.get("action") not in ("created", "updated"):
            continue
        try:
            rid = uuid.UUID(str(a.get("record_id")))
        except ValueError:
            continue
        if rid not in ids:
            ids.append(rid)
    return ids


def _parsed(where: Any) -> FilterNode | None:
    """A run filter as given (JSON text or already decoded) checked and parsed;
    None when there is none. Anything malformed is a ValidationError."""
    if where is None or where == "":
        return None
    if isinstance(where, str):
        try:
            where = json.loads(where)
        except json.JSONDecodeError as e:
            raise ValidationError(f"Run filter isn't valid JSON: {e}")
    return parse_run_filter(where)


def _summarise(value: object) -> str | None:
    """A short, readable form of a field value for a run's record of what
    changed. None stays None, a file shows its name, a list its length."""
    if value is None:
        return None
    if isinstance(value, dict):
        name = value.get("filename")
        if isinstance(name, str):
            return name
    if isinstance(value, (list, tuple)):
        return f"{len(value)} item{'' if len(value) == 1 else 's'}"
    text = str(value)
    return text if len(text) <= _VALUE_CHARS else text[: _VALUE_CHARS - 1] + "…"


# The status a chain shows for a follower that ran on many records: the most
# telling of its runs.
_CHAIN_RANK = {"running": 3, "pending": 2, "failed": 1}


class WorkflowJobService:
    def __init__(
        self, repo: WorkflowJobRepository, civex_dir: Path, config_store: ConfigStore
    ) -> None:
        self._repo = repo
        self._civex_dir = civex_dir
        # Where the kill switch is kept (config.toml locally), asked fresh each
        # time so a Stop in another process is seen at once.
        self._config_store = config_store
        # Reads the records a schedule is about: (query, limit) -> records.
        self._records: Callable[[Any, int], list[RecordDTO]] | None = None
        self._loaded: tuple[tuple, list[WorkflowDef]] | None = None

    def _load_workflows(self) -> list[WorkflowDef]:
        """Every parseable workflow. Every record write asks, so the files are
        only re-read when one has changed (name, size or mtime) -- a stat per
        file, not a YAML parse per file, per record."""
        wf_dir = self._civex_dir / "workflows"
        if not wf_dir.exists():
            return []
        paths = sorted(wf_dir.glob("*.yaml")) + sorted(wf_dir.glob("*.yml"))
        stamp = tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in paths)
        if self._loaded is not None and self._loaded[0] == stamp:
            return self._loaded[1]
        result: list[WorkflowDef] = []
        for path in paths:
            try:
                result.append(load_workflow(path))
            except Exception as e:
                log.warning("Skipping unparseable workflow file %s: %s", path, e)
        self._loaded = (stamp, result)
        return result

    def find_workflow(self, name: str) -> WorkflowDef | None:
        """Match by workflow name or filename stem (with or without .yaml/.yml extension)."""
        stem = name.removesuffix(".yml").removesuffix(".yaml")
        wf_dir = self._civex_dir / "workflows"
        for path in sorted(wf_dir.glob("*.yaml")) + sorted(wf_dir.glob("*.yml")):
            try:
                wf = load_workflow(path)
            except Exception as e:
                log.warning("Skipping unparseable workflow file %s: %s", path, e)
                continue
            if (
                wf.name == name
                or wf.name == stem
                or path.stem == name
                or path.stem == stem
            ):
                return wf
        return None

    # -- the kill switch ---------------------------------------------------------

    def is_paused(self) -> bool:
        """Whether automation is paused (see `AutomationConfig`). The one
        question every gate below asks, so the server, the terminal and every
        trigger agree."""
        return self._config_store.flag("automation", "paused")

    def set_paused(self, paused: bool) -> None:
        # Re-read the settings first: they hold other things too, and this must
        # never write back a stale copy over edits made meanwhile.
        config = self._config_store.load()
        config.automation.paused = paused
        self._config_store.save(config)

    def stop_all(self) -> int:
        """Stop automation: pause it (so nothing new is triggered or started)
        and cancel every waiting and running run. A running one stops before its
        next step. Returns how many runs were cancelled. Pausing comes first, so
        a run can't spawn more between the two."""
        self.set_paused(True)
        return self._repo.cancel_all_active(STOPPED_REASON)

    def resume(self) -> None:
        self.set_paused(False)

    def cancel_job(self, job_id: uuid.UUID) -> WorkflowJobDTO:
        """Cancel one run: a waiting one never starts, a running one stops before
        its next step. A finished run is left as it is."""
        job = self._repo.cancel(job_id, STOPPED_REASON)
        if job is None:
            raise NotFoundError(f"No job '{job_id}'")
        return job

    def delete_runs(self, ids: list[uuid.UUID]) -> int:
        """Delete runs, whatever their state, with their step logs. A waiting
        run never starts (claiming takes only a row still there); a running one
        stops before its next step (`should_stop` finds no row) and what it
        reports at the end is dropped; a finished one is just gone. The changes
        a run already made to records stay, in their history. How many were
        deleted."""
        return self._repo.delete_jobs(list(dict.fromkeys(ids)))

    def should_stop(self, job_id: uuid.UUID) -> bool:
        """Asked by a running job between steps: has it been cancelled (from
        another request or process), or has automation been paused?"""
        return self.is_paused() or self._repo.status_of(job_id) != "running"

    def automation_state(self) -> dict:
        return {
            "paused": self.is_paused(),
            "pending": self._repo.count(status="pending"),
            "running": self._repo.count(status="running"),
            "batch": None if self.is_paused() else self._repo.batch_stats(),
            "steps": self.running_steps(),
        }

    def running_steps(self) -> list[dict]:
        """Which step each running run is on and how far it has got, for the
        runs this process is running (`civex.workflows.progress`; a run in
        another process, such as `civex automation run`, isn't known here)."""
        running = self._repo.list_all(status="running", limit=20)
        if not running:
            return []
        return [
            {
                "job_id": p.job_id,
                "workflow": p.workflow,
                "step": p.step,
                "plugin": p.plugin,
                "done": p.done,
                "total": p.total,
                "message": p.message,
            }
            for p in RUNS.of([str(j.id) for j in running])
        ]

    def passing(
        self, wf: WorkflowDef, record_ids: list[Any], *, same_kind: bool = False
    ) -> list[Any]:
        """The ids among `record_ids` whose records satisfy `wf`'s
        `triggers.where`, in the order given: all of them, unchanged and with
        no query, when it has none. What every automatic start (a record
        trigger, a schedule, a finished workflow) is held to; a run started by
        hand is not. `same_kind` also keeps only records that exist and are of
        the workflow's kind (`record_schema`), for ids that may be of any kind
        (a finished workflow's records). A filter that can't be run (a field
        since renamed) is a ValidationError."""
        from civex.domain.query import RecordQuery

        where = wf.triggers.where if wf.triggers else None
        kind = record_kind(wf)
        if not record_ids or (where is None and not (same_kind and kind)):
            return list(record_ids)
        if self._records is None:
            raise ValidationError("This service can't read records.")
        hit: set[str] = set()
        for i in range(0, len(record_ids), _PASSING_CHUNK):
            chunk = [str(r) for r in record_ids[i : i + _PASSING_CHUNK]]
            found = self._records(
                RecordQuery(schema=kind, filter_tree=where, ids=chunk), len(chunk)
            )
            hit.update(str(r.id) for r in found)
        return [r for r in record_ids if str(r) in hit]

    def _passes(
        self, wf: WorkflowDef, record_ids: list[Any], *, same_kind: bool = False
    ) -> list[Any]:
        """`passing` for an automatic start, which must never fail the write
        or the tick that asked: a filter that can't be run starts nothing,
        with a warning."""
        try:
            return self.passing(wf, record_ids, same_kind=same_kind)
        except Exception as e:  # noqa: BLE001 - logged, nothing started
            log.warning(
                "Workflow '%s' not started: its `triggers.where` can't be checked (%s)",
                wf.name,
                e,
            )
            return []

    def trigger_for_record(
        self,
        record: RecordDTO,
        event: str,
        changed_fields: set[str] | None = None,
        depth: int = 0,
        changes: dict[str, tuple[object, object]] | None = None,
        cause: dict | None = None,
    ) -> list[WorkflowJobDTO]:
        """Enqueue jobs for every workflow whose trigger matches this event + schema.

        For record_updated, if the trigger declares a fields list and changed_fields is
        provided, only enqueue if at least one watched field actually changed.

        `changes` maps each changed field to its (before, after), and `cause`
        names the run whose own save this is ({job_id, workflow}), when there is
        one, or the run an undo undoes ({job_id, workflow, undo: True}): that
        workflow is not started again by its own undo. Both are kept on the job (`trigger_detail`) so a run can say exactly
        what started it, and a chain of runs can be followed back to its start.

        depth tracks how many workflow-triggered-by-workflow hops deep this call is.
        Jobs at or above MAX_JOB_DEPTH are silently dropped to break runaway chains.
        """
        if self.is_paused():
            return []
        if depth >= MAX_JOB_DEPTH:
            import logging

            logging.getLogger(__name__).warning(
                "Workflow loop detected: refusing to enqueue jobs at depth %d "
                "(record %s, event %s). Add `fields:` filter to your trigger to prevent this.",
                depth,
                record.id,
                event,
            )
            return []
        jobs: list[WorkflowJobDTO] = []
        undone = (cause or {}).get("workflow") if (cause or {}).get("undo") else None
        for wf in self.triggered_by(record.schema_name, event, changed_fields):
            if wf.name == undone:
                continue  # undoing a run does not start its workflow again
            if wf.triggers and wf.triggers.where is not None:
                if not self._passes(wf, [record.id]):
                    continue
            trigger_def = getattr(wf.triggers, event)
            watched = trigger_def.fields or []
            detail = {
                "changes": [
                    {
                        "field": name,
                        "before": _summarise(before),
                        "after": _summarise(after),
                        # With no `fields:` list, every field is watched.
                        "watched": not watched or name in watched,
                    }
                    for name, (before, after) in sorted((changes or {}).items())[
                        :_MAX_CHANGES
                    ]
                ],
                "caused_by": cause,
            }
            job = self._repo.enqueue(
                wf.name, record.id, event, depth=depth, trigger_detail=detail
            )
            jobs.append(job)
        return jobs

    def trigger_for_batch(
        self,
        records: list[RecordDTO],
        event: str,
        depth: int = 0,
        place: str = "device",
        cause: dict | None = None,
    ) -> list[WorkflowDef]:
        """Enqueue the runs for many records that changed together (a push,
        an import, a bulk edit): a `batch: true` workflow gets one run holding
        every matching record (`trigger_detail["record_ids"]`, the first as its
        anchor), any other one run per record, as `trigger_for_record`. Returns
        the workflows that were started."""
        if self.is_paused() or depth >= MAX_JOB_DEPTH or not records:
            return []
        started: dict[str, WorkflowDef] = {}
        by_schema: dict[str, list[RecordDTO]] = {}
        for r in records:
            by_schema.setdefault(r.schema_name, []).append(r)
        for schema_name, group in by_schema.items():
            for wf in self.triggered_by(schema_name, event, place=place):
                passed = set(self._passes(wf, [r.id for r in group]))
                chosen = [r for r in group if r.id in passed]
                if not chosen:
                    continue
                started[wf.name] = wf
                if wf.batch:
                    for i in range(0, len(chosen), MAX_RUN_RECORDS):
                        part = chosen[i : i + MAX_RUN_RECORDS]
                        self._repo.enqueue(
                            wf.name,
                            part[0].id,
                            event,
                            depth=depth,
                            trigger_detail={
                                "record_ids": [str(r.id) for r in part],
                                "caused_by": cause,
                            },
                        )
                else:
                    for r in chosen:
                        self._repo.enqueue(
                            wf.name,
                            r.id,
                            event,
                            depth=depth,
                            trigger_detail={"caused_by": cause},
                        )
        return list(started.values())

    def triggered_by(
        self,
        schema_name: str,
        event: str,
        changed_fields: set[str] | None = None,
        place: str = "device",
    ) -> list[WorkflowDef]:
        """The enabled workflows `event` on a record of `schema_name` starts,
        with `changed_fields` (for `record_updated`) held to a trigger's
        `fields:` list. The one matching rule: `trigger_for_record` enqueues a
        run for each, and a plan (a bulk edit's) counts them without enqueuing.
        Only workflows that run in `place` (`runs_on`: "device" here, "server"
        for a host that runs those) are matched.
        Pausing and the chain depth are the caller's to ask."""
        matched: list[WorkflowDef] = []
        for wf in self._load_workflows():
            if wf.triggers is None or not wf.enabled or wf.runs_on != place:
                continue
            trigger_def = getattr(wf.triggers, event, None)
            if trigger_def is None or trigger_def.schema_name != schema_name:
                continue
            if trigger_def.fields and changed_fields is not None:
                if not any(f in changed_fields for f in trigger_def.fields):
                    continue
            matched.append(wf)
        return matched

    def enqueue_manual(
        self,
        workflow_name: str,
        record: RecordDTO,
        input_data: dict | None = None,
    ) -> WorkflowJobDTO:
        if self.is_paused():
            raise ValidationError(PAUSED_MESSAGE)
        wf = self.find_workflow(workflow_name)
        if wf is not None and wf.runs_on != "device":
            raise ValidationError(
                f"'{wf.name}' runs on a {wf.runs_on}, not on this device."
            )
        return self._repo.enqueue(
            workflow_name,
            record.id,
            "manual",
            input_data=input_data,
        )

    def enqueue_many(
        self,
        wf: WorkflowDef,
        record_ids: list[uuid.UUID],
        input_data: dict | None = None,
    ) -> list[WorkflowJobDTO]:
        """Queue a manual run of `wf` for these records: a `batch: true`
        workflow gets runs of up to `MAX_RUN_RECORDS` records each (the first
        record is the anchor, all are in `trigger_detail["record_ids"]`), any
        other one run per record. Ids only, so a caller can go a page at a
        time; the caller commits. `input_data`: what each run starts with."""
        if self.is_paused():
            raise ValidationError(PAUSED_MESSAGE)
        if wf.runs_on != "device":
            raise ValidationError(f"'{wf.name}' runs on a {wf.runs_on}, not here.")
        if not wf.batch:
            return [
                self._repo.enqueue(wf.name, rid, "manual", input_data=input_data)
                for rid in record_ids
            ]
        return [
            self._repo.enqueue(
                wf.name,
                part[0],
                "manual",
                input_data=input_data,
                trigger_detail={"record_ids": [str(r) for r in part]}
                if len(part) > 1
                else None,
            )
            for part in (
                record_ids[i : i + MAX_RUN_RECORDS]
                for i in range(0, len(record_ids), MAX_RUN_RECORDS)
            )
        ]

    def enqueue_run(
        self,
        wf: WorkflowDef,
        records: list[RecordDTO],
        trigger: str = "manual",
        *,
        place: str = "device",
        depth: int = 0,
        input_data: dict | None = None,
    ) -> WorkflowJobDTO:
        """Queue one run of `wf` over `records` (one run holding them all when
        there are several: the first is its anchor, the rest in
        `trigger_detail["record_ids"]`). For a host that decides itself what to
        run (an API call, a schedule's tick) rather than waiting for a record
        trigger; the run executes later through `workflows.run.run_pending`.
        Refused for a paused project, an empty selection, or a workflow that
        runs in another place."""
        if self.is_paused():
            raise ValidationError(PAUSED_MESSAGE)
        if not records:
            raise ValidationError("A run needs at least one record.")
        if wf.runs_on != place:
            raise ValidationError(f"'{wf.name}' runs on a {wf.runs_on}, not here.")
        if depth >= MAX_JOB_DEPTH:
            raise ValidationError("Too many runs started by runs in a chain.")
        if len(records) > MAX_RUN_RECORDS:
            raise ValidationError(
                f"A run holds at most {MAX_RUN_RECORDS} records; this has {len(records)}."
            )
        detail = (
            {"record_ids": [str(r.id) for r in records]} if len(records) > 1 else None
        )
        return self._repo.enqueue(
            wf.name,
            records[0].id,
            trigger,
            depth=depth,
            input_data=input_data,
            trigger_detail=detail,
        )

    def enqueue_scheduled(
        self, wf: WorkflowDef, place: str = "server"
    ) -> list[WorkflowJobDTO]:
        """Queue the run(s) a workflow's schedule asks for now (the host's tick
        decides *when*, see `workflows.schedule`). With the schedule's `schema`
        the run is about the records of that kind that match its `where`, at most
        its `limit`: one run holding them all for a `batch` workflow, else one
        each; nothing matching, nothing runs. Without `schema` there is one run
        about no record. Paused automation queues nothing."""
        from civex.domain.query import RecordQuery

        schedule = wf.triggers.schedule if wf.triggers else None
        if schedule is None:
            raise ValidationError(f"'{wf.name}' has no schedule.")
        if self.is_paused() or not wf.enabled:
            return []
        if wf.runs_on != place:
            raise ValidationError(f"'{wf.name}' runs on a {wf.runs_on}, not here.")
        if schedule.schema_name is None:
            return [self._repo.enqueue(wf.name, None, "schedule")]
        if self._records is None:
            raise ValidationError("This service can't read records.")
        # The schedule's own `where` and the workflow's `triggers.where`, both.
        held = wf.triggers.where if wf.triggers else None
        wheres = [w for w in (schedule.where, held) if w is not None]
        tree = (
            None if not wheres else wheres[0] if len(wheres) == 1 else {"and": wheres}
        )
        records = self._records(
            RecordQuery(schema=schedule.schema_name, filter_tree=tree),
            schedule.limit,
        )
        if not records:
            return []
        if wf.batch:
            return [
                self.enqueue_run(
                    wf, records[i : i + MAX_RUN_RECORDS], "schedule", place=place
                )
                for i in range(0, len(records), MAX_RUN_RECORDS)
            ]
        return [self.enqueue_run(wf, [r], "schedule", place=place) for r in records]

    def claim_pending(
        self,
        place: str = "device",
        names: list[str] | None = None,
        job_ids: list[uuid.UUID] | None = None,
    ) -> WorkflowJobDTO | None:
        """The next waiting run, marked running; None when there is none or
        automation is paused. Every drain loop (server and terminal) takes its
        work from here, so pausing stops them all at once. With `job_ids`, only
        those runs can be claimed (a host running exactly the run it queued)."""
        if self.is_paused():
            return None
        if names is not None:
            return self._repo.claim_pending(only=names, job_ids=job_ids)
        # The project's own workflows: never take a run of one that runs
        # somewhere else (a server drain doesn't take device runs, nor the
        # reverse).
        elsewhere = [w.name for w in self._load_workflows() if w.runs_on != place]
        return self._repo.claim_pending(skip=elsewhere, job_ids=job_ids)

    def mark_cancelled(
        self,
        job_id: uuid.UUID,
        log: str | None = None,
        step_executions: list[dict] | None = None,
        affected_records: list[dict] | None = None,
    ) -> None:
        self._repo.mark_cancelled(
            job_id,
            log=log,
            step_executions=step_executions,
            affected_records=affected_records,
        )

    def mark_completed(
        self,
        job_id: uuid.UUID,
        log: str | None = None,
        step_executions: list[dict] | None = None,
        affected_records: list[dict] | None = None,
        place: str = "device",
    ) -> None:
        """Record a run as completed, then queue the workflows that follow it
        (`triggers.workflow_finished`) when it ran on a device (`place`); a
        host starts its own followers."""
        self._repo.mark_completed(
            job_id,
            log=log,
            step_executions=step_executions,
            affected_records=affected_records,
        )
        self._follow(job_id, succeeded=True, place=place)

    def mark_failed(
        self,
        job_id: uuid.UUID,
        envelope: ErrorEnvelope,
        log: str | None = None,
        step_executions: list[dict] | None = None,
        affected_records: list[dict] | None = None,
        place: str = "device",
    ) -> None:
        """`envelope` (CIVEX-143) is the single source for both the flat
        `error` message and the structured `error_details` -- every caller
        already builds one (`from_exception` at worst), so there's no reason
        to also pass the message as a separate string and risk it drifting
        from `envelope.message` (CIVEX-171). `step_executions` (CIVEX-117) is
        the per-step record of however far the run got before failing --
        optional because a failure before the first step ran has none to
        report. `affected_records` is the same idea for the records the run
        touched before it failed. On a device (`place`) the workflows that
        follow it either way (`when: finished`) are queued."""
        self._repo.mark_failed(
            job_id,
            envelope.to_dict(),
            log=log,
            step_executions=step_executions,
            affected_records=affected_records,
        )
        self._follow(job_id, succeeded=False, place=place)

    def mark_held(
        self,
        job_id: uuid.UUID,
        saving: dict,
        log: str | None = None,
        step_executions: list[dict] | None = None,
    ) -> None:
        """A run of a workflow with `review: true` that ended: nothing saved,
        its changes held in `saving["held"]` until someone approves or rejects
        them (`workflows.review`). Its followers wait for that."""
        self._repo.mark_completed(
            job_id, log=log, step_executions=step_executions, affected_records=[]
        )
        if self._repo.status_of(job_id) == "completed":  # not cancelled meanwhile
            self._repo.set_saving(job_id, saving, status="review")

    def set_saving(
        self,
        job_id: uuid.UUID,
        saving: dict | None,
        status: str | None = None,
        affected_records: list[dict] | None = None,
        place: str | None = None,
    ) -> None:
        """Keep how a run's saving went; with `status` move it on (a held run
        saved, rejected or expired). A held run saved on a device (`place`)
        queues the workflows that follow it."""
        self._repo.set_saving(job_id, saving, status, affected_records)
        if status == "completed" and place is not None:
            self._follow(job_id, succeeded=True, place=place)

    def held_before(self, when: datetime) -> list[uuid.UUID]:
        return self._repo.held_before(when)

    def savings_of(self, job_ids: list[uuid.UUID]) -> list[tuple[str, dict]]:
        """(status, saving) of those runs whose saving said something."""
        return self._repo.savings_of(job_ids)

    # -- one workflow after another ----------------------------------------------

    def _follow(self, job_id: uuid.UUID, *, succeeded: bool, place: str) -> None:
        """Queue the followers of a run that just ended, on a device only (a
        host starts the followers of its own runs itself). Never raises: the
        callers take an exception from `mark_*` as "outcome not recorded" and
        run the job again, so a follower that can't be queued is skipped with
        a warning, inside a savepoint so the session stays usable."""
        if place != "device":
            return
        try:
            with self._repo.savepoint():
                self._queue_followers(job_id, succeeded)
        except Exception as e:  # noqa: BLE001 - logged; the outcome stands
            log.warning(
                "Couldn't start the workflows that follow run %s: %s", job_id, e
            )

    def _chain(self, job: WorkflowJobDTO) -> set[str]:
        """The workflows in the chain of runs that led to `job` (its own
        included): followed back through `caused_by`, at most MAX_JOB_DEPTH
        runs."""
        names = {job.workflow_name}
        current: WorkflowJobDTO | None = job
        for _ in range(MAX_JOB_DEPTH):
            cause = ((current.trigger_detail if current else None) or {}).get(
                "caused_by"
            )
            if not isinstance(cause, dict):
                break
            if isinstance(cause.get("workflow"), str):
                names.add(cause["workflow"])
            try:
                current = self._repo.get_by_id(uuid.UUID(str(cause.get("job_id"))))
            except ValueError:
                break
            if current is None:
                break
            names.add(current.workflow_name)
        return names

    def chain_of(
        self, job: WorkflowJobDTO
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """The chain a run is in, for its page: the run whose end started it
        (`{workflow, run_id, status}`), and the runs its end started, one per
        workflow (a follower runs once per record), or while it has not
        ended, the workflows that will start then (`run_id` None)."""
        after = None
        cause = (job.trigger_detail or {}).get("caused_by")
        if isinstance(cause, dict) and cause.get("job_id"):
            try:
                parent = self._repo.get_by_id(uuid.UUID(str(cause["job_id"])))
            except ValueError:
                parent = None
            after = {
                "workflow": parent.workflow_name
                if parent
                else str(cause.get("workflow") or ""),
                "run_id": str(parent.id) if parent else None,
                "status": parent.status if parent else "completed",
            }
        followers = [
            w.name
            for w in self._load_workflows()
            if w.triggers is not None
            and w.triggers.workflow_finished is not None
            and w.triggers.workflow_finished.workflow == job.workflow_name
        ]
        then: list[dict[str, Any]] = []
        if not followers:
            return after, then
        if job.status in ("pending", "running"):
            return after, [
                {"workflow": n, "run_id": None, "status": "pending"} for n in followers
            ]
        by: dict[str, dict[str, Any]] = {}
        for name in followers:
            for f in self._repo.list_all(
                workflow=name, trigger=WORKFLOW_FINISHED, limit=200
            ):
                caused = (f.trigger_detail or {}).get("caused_by") or {}
                if str(caused.get("job_id")) != str(job.id):
                    continue
                link = by.setdefault(
                    name, {"workflow": name, "run_id": str(f.id), "status": f.status}
                )
                if _CHAIN_RANK.get(f.status, 0) > _CHAIN_RANK.get(link["status"], 0):
                    link["status"] = f.status
        then = list(by.values())
        return after, then

    def _queue_followers(self, job_id: uuid.UUID, succeeded: bool) -> None:
        if self.is_paused():
            return
        parent = self._repo.get_by_id(job_id)
        # A run stopped meanwhile stays stopped (its late outcome doesn't
        # change it): nothing follows it.
        if parent is None or parent.status != ("completed" if succeeded else "failed"):
            return
        followers = [
            wf
            for wf in self._load_workflows()
            if wf.enabled
            and wf.runs_on == "device"
            and wf.triggers is not None
            and wf.triggers.workflow_finished is not None
            and wf.triggers.workflow_finished.workflow == parent.workflow_name
            and (succeeded or wf.triggers.workflow_finished.when == "finished")
        ]
        if not followers:
            return
        depth = parent.depth + 1
        if depth >= MAX_JOB_DEPTH:
            log.warning(
                "Workflow chain too long: not starting what follows '%s' (run %s)",
                parent.workflow_name,
                job_id,
            )
            return
        chain = self._chain(parent)
        # On a device a run succeeds or fails whole: the records of a run that
        # succeeded all did, those of a failed one all count as failed (only
        # `when: finished` gets here then). The records it made or changed
        # count too; each follower keeps those of its own kind.
        records = follower_records(parent)
        cause = {"job_id": str(parent.id), "workflow": parent.workflow_name}
        for wf in followers:
            if wf.name in chain:
                continue  # a workflow already in the chain is never repeated
            if not records:
                if record_kind(wf) is None:
                    self._repo.enqueue(
                        wf.name,
                        None,
                        WORKFLOW_FINISHED,
                        depth=depth,
                        trigger_detail={"caused_by": cause},
                    )
                continue
            chosen = self._passes(wf, records, same_kind=True)
            if not chosen:
                continue
            parts = (
                [
                    chosen[i : i + MAX_RUN_RECORDS]
                    for i in range(0, len(chosen), MAX_RUN_RECORDS)
                ]
                if wf.batch
                else [[r] for r in chosen]
            )
            for part in parts:
                detail: dict[str, Any] = {"caused_by": cause}
                if len(part) > 1:
                    detail["record_ids"] = [str(r) for r in part]
                self._repo.enqueue(
                    wf.name,
                    part[0],
                    WORKFLOW_FINISHED,
                    depth=depth,
                    trigger_detail=detail,
                )

    def list_jobs(
        self,
        status: str | None = None,
        record_id: str | None = None,
        affected_record_id: str | None = None,
        offset: int = 0,
        limit: int | None = None,
        affected_schema: str | None = None,
        trigger: str | None = None,
        search: str | None = None,
        sort: str | None = None,
        workflow: str | None = None,
        where: Any = None,
    ) -> list[WorkflowJobDTO]:
        return self._repo.list_all(
            where=_parsed(where),
            workflow=workflow,
            affected_schema=affected_schema,
            trigger=trigger,
            search=search,
            sort=sort,
            status=status,
            record_id=record_id,
            affected_record_id=affected_record_id,
            offset=offset,
            limit=limit,
        )

    def count_jobs(
        self,
        status: str | None = None,
        record_id: str | None = None,
        affected_record_id: str | None = None,
        affected_schema: str | None = None,
        trigger: str | None = None,
        search: str | None = None,
        workflow: str | None = None,
        where: Any = None,
    ) -> int:
        return self._repo.count(
            where=_parsed(where),
            workflow=workflow,
            trigger=trigger,
            search=search,
            status=status,
            record_id=record_id,
            affected_record_id=affected_record_id,
            affected_schema=affected_schema,
        )

    def run_ids(
        self, where: Any, limit: int | None = 1000, search: str | None = None
    ) -> list[uuid.UUID]:
        """Ids of every run a filter (and search) matches, newest first, at
        most `limit` (None: all of them)."""
        return self._repo.ids_matching(_parsed(where), limit, search)

    def failure_groups(self, where: Any = None) -> list[dict]:
        """Failed runs a filter matches, grouped by workflow and what went wrong."""
        return self._repo.failure_groups(_parsed(where))

    def get_job(self, job_id: uuid.UUID) -> WorkflowJobDTO | None:
        return self._repo.get_by_id(job_id)

    def step_totals(self, job_ids: list[uuid.UUID]) -> list[dict[str, Any]]:
        """How each step went across these runs (one host run's civex runs)."""
        return self._repo.step_totals(job_ids)

    def run_rows(self, job_ids: list[uuid.UUID]) -> list[dict[str, Any]]:
        """These runs, light (record, a batch's records, status, seconds), in
        the order given."""
        return self._repo.run_rows(job_ids)

    def run_notes(
        self, job_ids: list[uuid.UUID], record_ids: list[str]
    ) -> dict[tuple[uuid.UUID, str], str]:
        """The last note each of these runs left on each of these records."""
        return self._repo.run_notes(job_ids, record_ids)

    def run_logs(
        self, job_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[str | None, str | None]]:
        """Each run's error and log, for a page of them."""
        return self._repo.run_logs(job_ids)

    def step_outputs(
        self, job_ids: list[uuid.UUID]
    ) -> list[tuple[str, str, dict[str, Any] | None, Any, uuid.UUID]]:
        """Each step of these runs, with what it took in and gave."""
        return self._repo.step_outputs(job_ids)

    def job_with_step(
        self, job_ids: list[uuid.UUID], step_id: str, record_id: uuid.UUID | None = None
    ) -> uuid.UUID | None:
        """One of these runs that reached `step_id`, a failed one first."""
        return self._repo.job_with_step(job_ids, step_id, record_id)

    def warnings_for_record(self, record_id: str, limit: int = 50) -> list[dict]:
        """What runs flagged about one record, newest run first."""
        return self._repo.warnings_for_record(record_id, limit)

    def count_active_for_workflow(self, workflow_name: str) -> int:
        """Pending/running jobs currently queued against this workflow name."""
        return self._repo.count_active_for_workflow(workflow_name)

    def failure_counts_by_step(self) -> dict[str, int]:
        """Failed step-execution count per plugin, most failures first."""
        counts = self._repo.failure_counts_by_step()
        assert isinstance(counts, dict)  # no bucket passed -> always the flat form
        return counts
