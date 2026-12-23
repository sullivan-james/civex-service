"""What a run's Save steps will save, and what saving it did.

A Save step only queues itself (`Pending.add`); no step sees a queued Save.
When the run ends, `Pending.save` saves them together, in step order, in one
transaction: all of it, or nothing. A run held for review is saved the same
way and undone, and what it would have done is kept as `Changes.ops`
(`workflows.review`).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from civex.workflows.workflow_context import WorkflowContext

#: Rows of the save stage a run keeps in detail; all are counted.
MAX_ROWS = 200


class Changes:
    """What was changed: counted per kind and field (`save_stage`) and, with
    `hold`, each change in full (`ops`), a record made here named "@n"."""

    def __init__(self, hold: bool = False) -> None:
        self.hold = hold
        self.seconds = 0.0
        self.ops: list[dict[str, Any]] = []
        self._made: dict[str, str] = {}
        self._rows: dict[tuple[str, str | None, str, str | None], dict[str, Any]] = {}

    def set(
        self,
        record: str,
        collection: str | None,
        kind: str,
        fields: dict[str, Any],
        unchanged: list[str],
    ) -> None:
        for name in fields:
            self._row(kind, collection, "update", name)["saved"] += 1
        for name in unchanged:
            self._row(kind, collection, "update", name)["unchanged"] += 1
        if self.hold and fields:
            ref = self._made.get(record, record)
            self.ops.append({"op": "set", "record": ref, "fields": fields})

    def create(
        self,
        record: str,
        collection: str,
        kind: str,
        fields: dict[str, Any],
        parent: str | None,
    ) -> None:
        self._row(kind, collection, "add", None)["saved"] += 1
        if not self.hold:
            return
        ref = self._made[record] = f"@{len(self._made) + 1}"
        self.ops.append(
            {
                "op": "create",
                "collection": collection,
                "kind": kind,
                "fields": fields,
                "parent": self._made.get(parent, parent) if parent else None,
                "ref": ref,
            }
        )

    def _row(
        self, kind: str, collection: str | None, op: str, field: str | None
    ) -> dict[str, Any]:
        return self._rows.setdefault(
            (kind, collection, op, field),
            {
                "kind": kind,
                "collection": collection,
                "op": op,
                "field": field,
                "saved": 0,
                "unchanged": 0,
            },
        )

    def save_stage(self, most: int = MAX_ROWS) -> dict[str, Any]:
        """Per kind and field, how many values were saved and how many already
        so: at most `most` rows, and the sums over all of them."""
        rows = sorted(
            self._rows.values(), key=lambda r: (str(r["kind"]), str(r["field"]))
        )
        return {
            "rows": [dict(r) for r in rows[:most]],
            "more_rows": max(0, len(rows) - most),
            "saved": sum(r["saved"] for r in rows),
            "unchanged": sum(r["unchanged"] for r in rows),
        }


class QueuedSave(Protocol):
    step: str
    total: int  # rows it holds, about

    def keep_files(self) -> None: ...
    def save(self, tick: Callable[[], None]) -> dict[str, Any]: ...


class _Undo(Exception):
    """Ends the save of a run held for review inside its savepoint."""


class Pending:
    def __init__(self) -> None:
        self.saves: list[QueuedSave] = []

    def add(self, save: QueuedSave) -> None:
        self.saves.append(save)

    def save(
        self,
        ctx: WorkflowContext,
        review: bool,
        done: Callable,
        check: Callable[[], None],
    ) -> None:
        """Save everything queued. `done(step, outputs, error)` is told what
        each Save came to. With `review`, what was saved is undone and kept on
        `ctx.changes`, and the run is `ctx.held`. `check` raises when the run
        has been stopped: asked first, and once more with everything saved but
        not yet kept, so a run stopped while it saves keeps nothing."""
        from civex.workflows.progress import RUNS, SaveProgress

        if not self.saves:
            return
        ctx.let_go()  # so a stop from another process is seen
        check()
        app, started = ctx._app_ctx, time.monotonic()
        ctx.changes.hold = review
        job = ctx.job_id
        sink = ctx.on_saving or (
            (lambda said: RUNS.saving(job, said)) if job is not None else None
        )
        going = SaveProgress(sum(s.total for s in self.saves), sink, ctx.changes)

        def each(what: Callable[[QueuedSave], Any]) -> None:
            for s in self.saves:
                try:
                    said = what(s)
                except Exception as e:
                    done(s.step, None, e)
                    raise
                if said is not None:
                    done(s.step, said, None)

        # The files first: undoing the records of a run held for review must
        # not forget files its changes still name.
        each(lambda s: s.keep_files())
        try:
            with (
                app.all_or_nothing(),
                app.history_svc.batch("workflow", ctx.workflow_name or "", job),
            ):
                each(lambda s: s.save(going.tick))
                check()
                if review and ctx.changes.ops:
                    raise _Undo()
        except _Undo:
            ctx.held = True
            ctx.affected_records.clear()
        finally:
            ctx.changes.seconds = time.monotonic() - started
        going.end()
