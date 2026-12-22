"""What a workflow may change, and the check every change it saves goes through.

A workflow declares it under `may_change:` (`ChangeRule`): which collections or
kinds of record, which of their fields (or all), and what it may do there:

    may_change:
      - kind: Book
        fields: [status, cover]
        can: [update, add_files]
      - collection: Loans
        can: [add]

`fields` limits what an update or a file change may touch; a record it may
`add` is added whole. Empty, it may change nothing. Left out, its built-in
steps save what their own settings name (so a workflow made only of built-ins
works without one) and code steps' proposals save nothing. `ChangeGate` holds a run to it: the
run's `WorkflowContext` asks it before every write, whichever step makes it
(a code step's proposal saved when the run ends, or a built-in). A change it
refuses is not saved and is noted (`refused`) with a plain reason; the rest of
the run, and the rest of that record's changes, still save. What it lets
through is noted too (`ops`), so a run held for review (`review: true`) can
save exactly that later. A trial is held to it the same way, so it shows what
a run would save; it also notes what it wanted to change (`wanted`), from
which the editor fills in the declaration. Per kind and field, what was saved,
not allowed and already so is the run's save stage (`save_stage`).

A host's own caps (the permissions it hands the run) stay outside this: the
declaration only narrows what the run may do within them.
"""

from __future__ import annotations

from datetime import timedelta
from collections.abc import Iterable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from civex.domain.exceptions import ValidationError

#: What a rule may allow.
OPS = ("add", "update", "delete", "add_files", "remove_files")
Op = Literal["add", "update", "delete", "add_files", "remove_files"]
#: How long changes held for review wait to be approved before they lapse.
REVIEW_DAYS = 14
REVIEW_FOR = timedelta(days=REVIEW_DAYS)
#: The most refusals (and held changes) a run keeps in detail; all are counted.
MAX_NOTED = 200
_FILE_DTYPES = ("file", "file_list")


class ChangeRule(BaseModel):
    """One entry of `may_change`: records of `kind` and/or in `collection`
    (at least one), their `fields` (None: all), and what may be done (`can`)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    collection: str | None = None
    kind: str | None = None
    fields: list[str] | None = None
    can: list[Op] = Field(min_length=1)

    @field_validator("can")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))

    @model_validator(mode="after")
    def _names_something(self) -> "ChangeRule":
        if not self.collection and not self.kind:
            raise ValueError(
                "an entry of `permissions.data` names a `collection` or a `kind`"
            )
        return self

    def covers(self, collection: str | None, kind: str | None) -> bool:
        return (self.collection is None or self.collection == collection) and (
            self.kind is None or self.kind == kind
        )


class NotInMayChange(ValidationError):
    """A change the workflow's `may_change` does not allow. A `ValidationError`,
    so a built-in that skips a refused row skips this one too."""


def _where(kind: str | None, collection: str | None) -> str:
    what = f"a {kind} record" if kind else "a record"
    return f"{what} in {collection}" if collection else what


class ChangeGate:
    """Holds a run to its workflow's `may_change` (see the module doc)."""

    def __init__(self, rules: list[ChangeRule] | None, observe: bool = False) -> None:
        # None: the workflow declares nothing, so its built-in steps' own
        # changes pass and code steps' proposals are held to no rule at all.
        self.declared = rules is not None
        self.rules = list(rules or [])
        self.observe = observe
        # True while a code step's proposal is being saved (`workflows.pending`).
        self.by_proposal = False
        self.refused: list[dict[str, Any]] = []
        self.refused_count = 0
        # What was let through, in order, to save again later (review):
        # {"op": "set"|"create"|"delete", ...}; created records as "@n".
        self.ops: list[dict[str, Any]] = []
        self._made: dict[str, str] = {}  # id of a record made in this run -> "@n"
        # {(collection, kind): {"ops": set, "fields": set}}: what was asked.
        self._wanted: dict[tuple[str | None, str | None], dict[str, set[str]]] = {}
        # The save stage (`save_stage`): per (kind, collection, op, field), how
        # many changes were saved, not allowed (and why) and already so.
        self._rows: dict[tuple[str | None, str | None, str, str | None], dict] = {}

    # -- asking -------------------------------------------------------------

    def _rules_for(self, collection: str | None, kind: str | None) -> list[ChangeRule]:
        return [r for r in self.rules if r.covers(collection, kind)]

    def allows(
        self,
        collection: str | None,
        kind: str | None,
        op: str,
        field: str | None = None,
    ) -> bool:
        return any(
            op in r.can
            and (field is None or op == "add" or r.fields is None or field in r.fields)
            for r in self._rules_for(collection, kind)
        )

    def _want(
        self, collection: str | None, kind: str | None, op: str, field: str | None
    ) -> None:
        w = self._wanted.setdefault((collection, kind), {"ops": set(), "fields": set()})
        w["ops"].add(op)
        if field is not None:
            w["fields"].add(field)

    def _note(
        self,
        record: Any,
        collection: str | None,
        kind: str | None,
        op: str,
        field: str | None,
        label: str | None,
        step: str | None,
    ) -> None:
        self.refused_count += 1
        if len(self.refused) >= MAX_NOTED:
            return
        name = label or field
        reason = {
            "update": f"changes {name}, which this workflow may not change",
            "add_files": f"adds files to {name}, which this workflow may not do",
            "remove_files": f"removes files from {name}, which this workflow may not do",
            "add": f"adds {_where(kind, collection)}, which this workflow may not do",
            "delete": f"deletes {_where(kind, collection)}, which this workflow may not do",
        }[op]
        self.refused.append(
            {
                "record_id": str(getattr(record, "id", "") or "") or None,
                "name": getattr(record, "natural_name", None),
                "kind": kind,
                "collection": collection,
                "op": op,
                "field": field,
                "reason": reason,
                "step": step,
            }
        )

    def check(
        self,
        record: Any,
        collection: str | None,
        kind: str | None,
        op: str,
        field: str | None = None,
        label: str | None = None,
        step: str | None = None,
    ) -> bool:
        """Whether this one change may be saved; a refusal is noted. In a trial
        (`observe`) always yes, the refusal noted all the same."""
        self._want(collection, kind, op, field)
        if (not self.declared and not self.by_proposal) or self.allows(
            collection, kind, op, field
        ):
            # Allowed (a built-in step, in a workflow that declares nothing,
            # saves what its settings name).
            self._row(collection, kind, op, field)["saved"] += 1
            return True
        self._note(record, collection, kind, op, field, label, step)
        row = self._row(collection, kind, op, field)
        row["not_allowed"] += 1
        row["reason"] = row["reason"] or self._why_not(collection, kind, op)
        return self.observe

    def unchanged(
        self, collection: str | None, kind: str | None, field: str | None
    ) -> None:
        """A field a proposal sets to the value it already holds: nothing to
        save."""
        self._row(collection, kind, "update", field)["unchanged"] += 1

    def _row(
        self, collection: str | None, kind: str | None, op: str, field: str | None
    ) -> dict[str, Any]:
        key = (kind, collection, op, field if op not in ("add", "delete") else None)
        row = self._rows.get(key)
        if row is None:
            row = self._rows[key] = {
                "kind": kind,
                "collection": collection,
                "op": op,
                "field": key[3],
                "saved": 0,
                "not_allowed": 0,
                "unchanged": 0,
                "reason": None,
            }
        return row

    def _why_not(self, collection: str | None, kind: str | None, op: str) -> str:
        """Why a change is not allowed, short: "Selection: can't edit"."""
        what = kind or collection or "Records"
        verb = {
            "update": "edit",
            "add_files": "add files",
            "remove_files": "remove files",
            "add": "add records",
            "delete": "delete records",
        }[op]
        if op in ("update", "add_files", "remove_files") and any(
            op in r.can for r in self._rules_for(collection, kind)
        ):
            return f"{what}: can't {verb} this field"
        return f"{what}: can't {verb}"

    def tally(self) -> dict[tuple, tuple[int, int, int, str | None]]:
        """Each row's counts now, to tell what one save added (`said_of_save`)."""
        return {
            k: (r["saved"], r["not_allowed"], r["unchanged"], r["reason"])
            for k, r in self._rows.items()
        }

    def save_stage(self) -> dict[str, Any]:
        """The run's save, per kind and field: `rows` (at most `MAX_NOTED`,
        those with something not allowed first) with `saved`, `not_allowed`,
        `unchanged` and `reason`, and those three summed over every row."""
        rows = sorted(
            self._rows.values(),
            key=lambda r: (not r["not_allowed"], str(r["kind"]), str(r["field"])),
        )
        return {
            "rows": [dict(r) for r in rows[:MAX_NOTED]],
            "more_rows": max(0, len(rows) - MAX_NOTED),
            "saved": sum(r["saved"] for r in rows),
            "not_allowed": sum(r["not_allowed"] for r in rows),
            "unchanged": sum(r["unchanged"] for r in rows),
        }

    # -- what was let through ---------------------------------------------

    def ref(self, record_id: str) -> str:
        """`record_id` as held: "@n" for a record this run made."""
        return self._made.get(str(record_id), str(record_id))

    def made(self, record_id: str) -> str:
        ref = f"@{len(self._made) + 1}"
        self._made[str(record_id)] = ref
        return ref

    def wanted(self) -> list[dict[str, Any]]:
        """What the run asked to change, as `may_change` entries that would
        allow it all (by kind and collection; fields named when only updates
        and file changes were asked)."""
        out = []
        for (collection, kind), w in self._wanted.items():
            entry: dict[str, Any] = {}
            if collection:
                entry["collection"] = collection
            if kind:
                entry["kind"] = kind
            if not entry:
                continue
            ops = w["ops"]
            if ops <= {"update", "add_files", "remove_files"} and w["fields"]:
                entry["fields"] = sorted(w["fields"])
            entry["can"] = [o for o in OPS if o in ops]
            out.append(entry)
        return out

    def summary(self) -> dict[str, Any]:
        return {
            "not_allowed": list(self.refused),
            "not_allowed_count": self.refused_count,
            "save": self.save_stage(),
        }


def file_shas(value: Any) -> set[str]:
    """The files a field's value holds, by sha256."""
    items = value if isinstance(value, list) else [value]
    return {str(v["sha256"]) for v in items if isinstance(v, dict) and v.get("sha256")}


def field_ops(dtype: str | None, before: Any, after: Any) -> list[str]:
    """What setting a field from `before` to `after` does: `update` for a value,
    `add_files` / `remove_files` for a file field."""
    if dtype not in _FILE_DTYPES:
        return ["update"]
    was, now = file_shas(before), file_shas(after)
    ops = []
    if now - was:
        ops.append("add_files")
    if was - now:
        ops.append("remove_files")
    return ops or ["update"]


#: The permission action each operation a rule allows needs when it saves.
_OP_ACTIONS: dict[str, tuple[str, ...]] = {
    "add": ("write_records",),
    "update": ("write_records",),
    "delete": ("delete",),
    "add_files": ("write_records", "add_files"),
    "remove_files": ("write_records", "delete_files"),
}


def save_actions(rules: Iterable[ChangeRule]) -> set[str]:
    """The permission actions saving what `rules` allow needs: `update` on a
    kind needs `write_records`, `delete` needs `delete`, and so on."""
    return {a for r in rules for op in r.can for a in _OP_ACTIONS.get(op, ())}


def parse_rules(raw: Any) -> list[ChangeRule]:
    """`may_change` as rules (None or empty: none)."""
    return [ChangeRule.model_validate(r) for r in raw or []]


def _changes(n: int) -> str:
    return f"{n} change" if n == 1 else f"{n} changes"


def said_of_save(
    before: dict[tuple, tuple[int, int, int, str | None]],
    after: dict[tuple, tuple[int, int, int, str | None]],
    trial: bool = False,
) -> list[str]:
    """The save stage's log lines for what one save did (`before` and `after`
    are `ChangeGate.tally()`): saved, not allowed and why, unchanged."""
    saved = not_allowed = unchanged = 0
    reasons: list[str] = []
    for key, (s, n, u, reason) in after.items():
        s0, n0, u0, _ = before.get(key, (0, 0, 0, None))
        saved += s - s0
        not_allowed += n - n0
        unchanged += u - u0
        if n > n0 and reason and reason not in reasons:
            reasons.append(reason)
    lines = []
    if saved:
        lines.append(f"{'Would save' if trial else 'Saved'} {_changes(saved)}")
    if not_allowed:
        why = "; ".join(reasons[:3]) + ("; …" if len(reasons) > 3 else "")
        lines.append(f"Not allowed: {_changes(not_allowed)} ({why})")
    if unchanged:
        lines.append(f"Unchanged: {_changes(unchanged)}")
    return lines
