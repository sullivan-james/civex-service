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
save exactly that later. In a trial the gate refuses nothing (`observe`): it
notes what would be refused, and what the trial wanted to change (`wanted`),
from which the editor fills in the declaration.

A host's own caps (the permissions it hands the run) stay outside this: the
declaration only narrows what the run may do within them.
"""

from __future__ import annotations

from datetime import timedelta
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
        # True while a code step's proposal is being saved (`step_contract`).
        self.by_proposal = False
        self.refused: list[dict[str, Any]] = []
        self.refused_count = 0
        # What was let through, in order, to save again later (review):
        # {"op": "set"|"create"|"delete", ...}; created records as "@n".
        self.ops: list[dict[str, Any]] = []
        self._made: dict[str, str] = {}  # id of a record made in this run -> "@n"
        # {(collection, kind): {"ops": set, "fields": set}}: what was asked.
        self._wanted: dict[tuple[str | None, str | None], dict[str, set[str]]] = {}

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
        if not self.declared and not self.by_proposal:
            return True  # a built-in step, in a workflow that declares nothing
        if self.allows(collection, kind, op, field):
            return True
        self._note(record, collection, kind, op, field, label, step)
        return self.observe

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


def parse_rules(raw: Any) -> list[ChangeRule]:
    """`may_change` as rules (None or empty: none)."""
    return [ChangeRule.model_validate(r) for r in raw or []]
