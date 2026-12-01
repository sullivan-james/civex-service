"""A workflow's test set: the records it is tested on and what each should become.

`test:` on a workflow names records (`records`) and/or a filter (`where`, on the
kind the workflow runs on). Testing tries the workflow on every one through the
same trial path as Try, saving nothing. What a record should become is what it
holds now, unless `expect` pins a value, so an unchanged workflow on good
records passes and a change that alters a field shows as a difference.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from civex.domain.exceptions import CivexError, NotFoundError, ValidationError

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.workflows.definition import WorkflowDef


@dataclass
class TestRow:
    """One field of one record: what it holds now, what the workflow would make
    it, and what was expected (`pinned`: the test set says so, else it is what
    is there now)."""

    __test__ = False

    field: str
    label: str
    now: Any
    after: Any
    expected: Any
    pinned: bool
    match: bool

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class RecordTest:
    __test__ = False

    record_id: str
    name: str | None
    # The workflow ran (False: it failed, or could not be tried on the record).
    ran: bool
    error: str | None = None
    rows: list[TestRow] = field(default_factory=list)

    @property
    def match(self) -> bool:
        return self.ran and all(r.match for r in self.rows)

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "name": self.name,
            "ran": self.ran,
            "error": self.error,
            "match": self.match,
            "rows": [r.to_dict() for r in self.rows],
        }


@dataclass
class TestSetResult:
    __test__ = False

    results: list[RecordTest]

    @property
    def matching(self) -> int:
        return sum(1 for r in self.results if r.match)

    def summary(self) -> str:
        total = len(self.results)
        if total == 0:
            return "No records to test on"
        differs = total - self.matching
        text = f"{self.matching} of {total} match"
        return (
            f"{text} · {differs} differ{'s' if differs == 1 else ''}"
            if differs
            else text
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "total": len(self.results),
            "matching": self.matching,
            "results": [r.to_dict() for r in self.results],
        }


def record_ids(ctx: AppContext, wf: WorkflowDef) -> list[str]:
    """The records of the test set: those named, then those the filter finds
    (each once, at most `limit` in all)."""
    from civex.domain.query import RecordQuery

    ts = wf.test
    if ts is None:
        raise ValidationError(f"'{wf.name}' has no `test:` to run.")
    ids = list(dict.fromkeys(ts.records))
    if ts.where is not None:
        if not wf.record_schema:
            raise ValidationError(
                "A test set that finds records with `where` needs the workflow's "
                "`record_schema`."
            )
        found = ctx.record_svc.query_records(
            RecordQuery(schema=wf.record_schema, filter_tree=ts.where), ts.limit
        )
        ids.extend(str(r.id) for r in found if str(r.id) not in ids)
    if not ids:
        raise ValidationError(
            "The test set names no records and its `where` found none."
        )
    return ids[: ts.limit]


def _same(a: Any, b: Any) -> bool:
    return a == b or (a is not None and b is not None and str(a) == str(b))


def run_test_set(
    ctx: AppContext,
    wf: WorkflowDef,
    scripts: dict[str, str] | None = None,
    ids: list[str] | None = None,
) -> TestSetResult:
    """Try `wf` on each record of its test set, saving nothing, and compare each
    with what it should become. One after the other: the trials share the
    session and are all undone."""
    from civex.workflows.trial import try_workflow

    ts = wf.test
    if ts is None:
        raise ValidationError(f"'{wf.name}' has no `test:` to run.")
    results: list[RecordTest] = []
    for rid in ids if ids is not None else record_ids(ctx, wf):
        try:
            record = ctx.record_svc.get(rid)
        except (NotFoundError, ValueError):
            results.append(RecordTest(rid, None, False, "No such record."))
            continue
        out = RecordTest(str(record.id), record.natural_name, True)
        try:
            trial = try_workflow(ctx, wf, str(record.id), scripts=scripts)
        except CivexError as e:
            results.append(RecordTest(str(record.id), out.name, False, str(e)))
            continue
        if not trial.ok:
            message = (trial.error or {}).get("message") or "The workflow failed."
            results.append(RecordTest(str(record.id), out.name, False, message))
            continue
        pins = ts.expect.get(str(record.id)) or ts.expect.get(rid) or {}
        after: dict[str, tuple[Any, Any, str]] = {}
        for change in trial.changes:
            if change.record_id == str(record.id):
                for f in change.fields:
                    after[f.field] = (f.before, f.after, f.label)
        for name in dict.fromkeys([*after, *pins]):
            now, got, label = after.get(
                name, (record.data.get(name), record.data.get(name), name)
            )
            pinned = name in pins
            expected = pins[name] if pinned else now
            out.rows.append(
                TestRow(name, label, now, got, expected, pinned, _same(got, expected))
            )
        results.append(out)
    return TestSetResult(results)
