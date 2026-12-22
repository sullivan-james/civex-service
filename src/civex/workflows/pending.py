"""What a run's Saves would change, held until the run ends and saved then,
together, through the run's context, so validation, history and triggers apply
as for any change. No step sees what is pending. A run that fails before it
saves keeps nothing of it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from civex.domain.exceptions import StepContractError


@dataclass
class Proposal:
    """What a Save would change: files already stored, so `set` and the created
    records' fields hold their file references. Nothing is written by making one."""

    step: str
    set: dict[str, dict[str, Any]]
    create: list[dict[str, Any]]
    delete: list[str]
    anchor: dict[str, str | None]  # given record id -> its collection


class Pending:
    def __init__(self) -> None:
        self.proposals: list[Proposal] = []
        # What the last `apply` did (saved, not allowed and why, unchanged):
        # the save stage's log, counts only.
        self.said: list[str] = []

    def add(self, proposal: Proposal) -> str | None:
        """Keep `proposal`; what it proposes, for the step's log."""
        if proposal.set or proposal.create or proposal.delete:
            self.proposals.append(proposal)
        return said_of(proposal)

    def __bool__(self) -> bool:
        return bool(self.proposals)

    def counts(self) -> dict[str, int]:
        """What applying would do: records whose fields change, made, deleted."""
        changed: set[str] = set()
        gone: set[str] = set()
        made = 0
        for p in self.proposals:
            changed |= set(p.set)
            gone |= set(p.delete)
            made += len(p.create)
        return {
            "records_set": len(changed - gone),
            "records_created": made,
            "records_deleted": len(gone),
        }

    def apply(
        self, ctx: Any, on_progress: Callable[[dict[str, Any]], None] | None = None
    ) -> dict[str, int]:
        """Write everything pending, in the order the steps proposed it.
        `on_progress` is told how far it has got as it goes
        (`progress.SaveProgress`)."""
        from civex.workflows.may_change import said_of_save
        from civex.workflows.progress import SaveProgress

        counts = self.counts()
        proposals, self.proposals = self.proposals, []
        gate = getattr(ctx, "gate", None)
        before = gate.tally() if gate is not None else {}
        going = (
            SaveProgress(sum(_size(p) for p in proposals), on_progress, gate)
            if on_progress is not None and proposals
            else None
        )
        for p in proposals:
            apply_proposal(ctx, p, tick=going.tick if going is not None else None)
        if going is not None:
            going.end()
        said = (
            said_of_save(
                before,
                gate.tally(),
                trial=getattr(ctx, "trial_scope", None) is not None,
            )
            if gate is not None
            else []
        )
        self.said = said or ["Nothing to save"]
        return counts


def _size(p: Proposal) -> int:
    """How many record changes applying `p` makes (`apply_proposal` ticks)."""
    return len(p.set) + len(p.create) + len(p.delete)


def _records(n: int) -> str:
    return f"{n} record" if n == 1 else f"{n} records"


def said_of(proposal: Proposal) -> str | None:
    """What a step proposed, one line for its log (counts and field names,
    never values): "Proposed: 56 fields on 1 record (dc_mean, …)"."""
    parts = []
    n = sum(len(f) for f in proposal.set.values())
    if n:
        names = sorted({k for f in proposal.set.values() for k in f})
        named = ", ".join(names[:5]) + (", …" if len(names) > 5 else "")
        parts.append(
            f"{n} field{'' if n == 1 else 's'} on {_records(len(proposal.set))}"
            + (f" ({named})" if named else "")
        )
    if proposal.create:
        parts.append(f"{_records(len(proposal.create))} to add")
    if proposal.delete:
        parts.append(f"{_records(len(proposal.delete))} to delete")
    return "Proposed: " + "; ".join(parts) if parts else None


def apply_proposal(
    ctx: Any, proposal: Proposal, tick: Callable[[], None] | None = None
) -> None:
    """Write what `proposal` holds through the run's context (validation,
    history, triggers): fields, then new records, then deletes. A refusal
    names the step that proposed the change. `tick` is called once for each
    record change, whether it was saved or left out."""
    try:
        _apply_proposal(ctx, proposal, tick or _no_tick)
    except Exception as e:
        if not proposal.step:
            raise
        raise StepContractError(
            f"what step '{proposal.step}' changed was refused: {e}"
        ) from e


def _no_tick() -> None:
    pass


def _apply_proposal(ctx: Any, proposal: Proposal, tick: Callable[[], None]) -> None:
    """Each change on its own: one the workflow's `may_change` refuses
    (`NotInMayChange`, noted by the gate) is left out and the rest still save;
    a record made under a refused one is refused with it."""
    from civex.workflows.may_change import NotInMayChange

    ctx.saving_step = proposal.step or None
    gate = getattr(ctx, "gate", None)
    if gate is not None:
        gate.by_proposal = True
    try:
        may_delete = getattr(ctx, "may_delete", lambda rid: True)
        going = {rid for rid in proposal.delete if may_delete(rid)}
        for rid, fields in proposal.set.items():
            tick()
            if rid in going:  # no use setting what is about to go
                continue
            ctx.patch_record(rid, fields)
        made: dict[str, str | None] = {}  # `@ref` -> the id made (None: refused)
        for c in proposal.create:
            tick()
            dataset = c.get("collection")
            parent = c.get("parent")
            if parent and parent.startswith("@"):
                parent = made.get(parent)
                if parent is None:
                    if c.get("ref") is not None:
                        made["@" + str(c["ref"])] = None
                    continue  # its parent was not saved
            if dataset is None:
                if parent in proposal.anchor:
                    dataset = proposal.anchor[parent]
                elif parent:
                    found = ctx.get_record(parent)
                    dataset = found.dataset_name if found else None
                else:
                    dataset = next(iter(proposal.anchor.values()), None)
                dataset = dataset or (ctx.dataset.name if ctx.dataset else None)
            if dataset is None:
                raise StepContractError("'create' needs a 'collection' here")
            try:
                rec = ctx.create_record(
                    dataset, c["schema"], c.get("fields", {}), parent
                )
            except NotInMayChange:
                rec = None
            if c.get("ref") is not None:
                made["@" + str(c["ref"])] = str(rec.id) if rec is not None else None
        for rid in proposal.delete:
            tick()
            try:
                ctx.delete_record(rid)
            except NotInMayChange:
                pass
    finally:
        ctx.saving_step = None
        if gate is not None:
            gate.by_proposal = False


def summarize_updates(changes: Proposal, records: list[Any]) -> dict[str, Any] | None:
    """What `changes` do to records, as the editor lists it: how many are updated
    and which fields, how many are made or deleted, and the first few changes as `{record, name, field, old, new}`; None when it does none.
    A file is shown as `{file, size}`, any other value as text of at most
    `CHANGE_CHARS`."""
    by_id = {str(r.id): r for r in records}

    def clip(v: Any) -> Any:
        if isinstance(v, dict) and "sha256" in v and "filename" in v:
            return {"file": str(v["filename"]), "size": v.get("size")}
        text = v if isinstance(v, str) else json.dumps(v, default=str)
        return text if len(text) <= CHANGE_CHARS else text[:CHANGE_CHARS] + "…"

    fields: list[str] = []
    preview: list[dict[str, Any]] = []
    for rid, patch in changes.set.items():
        rec = by_id.get(rid)
        for f, v in patch.items():
            if f not in fields:
                fields.append(f)
            if len(preview) < 5:
                preview.append(
                    {
                        "record": rid,
                        "name": getattr(rec, "natural_name", None),
                        "field": f,
                        "old": clip(rec.data.get(f)) if rec is not None else None,
                        "new": clip(v),
                    }
                )
    summary = {
        "records": len(changes.set),
        "fields": fields[:20],
        "kinds": _changes_by_kind(changes, by_id, clip),
        "created": len(changes.create),
        "deleted": len(changes.delete),
        "preview": preview,
    }
    return (
        summary if any(summary[k] for k in ("records", "created", "deleted")) else None
    )


#: Rows kept per kind for the table of changes (the editor's, a run's page).
KIND_ROWS = 200
#: Characters kept of a value in it.
CHANGE_CHARS = 2_000


def _id_or_none(v: Any) -> str | None:
    return None if v is None or v == "" else str(v)


def _collection_of(rec: Any) -> str | None:
    """The collection a record is in, for leaving its row out for a caller who
    may not read there."""
    return _id_or_none(getattr(rec, "dataset_id", None))


def _changes_by_kind(
    changes: Proposal, by_id: dict[str, Any], clip: Any
) -> list[dict[str, Any]]:
    """The changes grouped by kind of record, for "Creates 14 Line records ·
    Updates Status on 1 Order" and a table per kind: `{kind, created,
    updated, deleted, fields, rows}`, a row being `{record, name, op,
    values: {field: {old, new}}}` (at most `KIND_ROWS` a kind)."""
    kinds: dict[str, dict[str, Any]] = {}

    def of(kind: str | None) -> dict[str, Any]:
        k = kind or "record"
        if k not in kinds:
            kinds[k] = {
                "kind": k,
                "created": 0,
                "updated": 0,
                "deleted": 0,
                "fields": [],
                "rows": [],
            }
        return kinds[k]

    def row(g: dict[str, Any], r: dict[str, Any]) -> None:
        for f in r["values"]:
            if f not in g["fields"] and len(g["fields"]) < 20:
                g["fields"].append(f)
        if len(g["rows"]) < KIND_ROWS:
            g["rows"].append(r)

    for c in changes.create:
        g = of(c.get("schema"))
        g["created"] += 1
        vals = {
            f: {"old": None, "new": clip(v)} for f, v in (c.get("fields") or {}).items()
        }
        row(
            g,
            {
                "record": None,
                "name": None,
                "op": "create",
                "collection": _id_or_none(c.get("collection")),
                "values": vals,
            },
        )
    for rid, patch in changes.set.items():
        rec = by_id.get(rid)
        g = of(getattr(rec, "schema_name", None))
        g["updated"] += 1
        vals = {
            f: {
                "old": clip(rec.data.get(f))
                if rec is not None and f in rec.data
                else None,
                "new": clip(v),
            }
            for f, v in patch.items()
        }
        name = getattr(rec, "natural_name", None)
        row(
            g,
            {
                "record": rid,
                "name": name,
                "op": "update",
                "collection": _collection_of(rec),
                "values": vals,
            },
        )
    for rid in changes.delete:
        rec = by_id.get(rid)
        g = of(getattr(rec, "schema_name", None))
        g["deleted"] += 1
        name = getattr(rec, "natural_name", None)
        row(
            g,
            {
                "record": rid,
                "name": name,
                "op": "delete",
                "collection": _collection_of(rec),
                "values": {},
            },
        )
    return list(kinds.values())
