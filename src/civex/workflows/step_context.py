"""What a program step is given beyond its own records: fields of the records
above them (`context`) and files from another collection (`lookup`).

Both are resolved for a whole batch at once: `context` in one query per level
of the record tree, a `lookup` once per distinct key. Pure of any run: they
read through the context's services, so the actor's permissions apply.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from civex.domain.exceptions import PluginExecutionError
from civex.workflows import step_cli
from civex.workflows.definition import _PLACEHOLDER, MAX_CHILDREN

if TYPE_CHECKING:
    from civex.workflows.workflow_context import WorkflowContext
    from civex.workflows.definition import Lookup, StepRun

_MAX_DEPTH = 12


def resolve_context(
    ctx: WorkflowContext, records: list[Any], spec: StepRun
) -> dict[str, dict[str, Any]]:
    """`{record id: {name: value}}` for each `context` entry. A record with no
    ancestor of that schema gets None. Walks up one level at a time, fetching
    every record's parent in one query per level."""
    out: dict[str, dict[str, Any]] = {
        str(r.id): {n: None for n in spec.context} for r in records
    }
    if not spec.context:
        return out
    wanted: dict[str, list[tuple[str, str]]] = {}
    for name, path in spec.context.items():
        schema, field = path.split(".", 1)
        wanted.setdefault(schema, []).append((name, field))
    tips = {str(r.id): r for r in records}
    for _ in range(_MAX_DEPTH):
        for rid, tip in tips.items():
            for name, field in wanted.get(tip.schema_name or "", []):
                if out[rid][name] is None:
                    out[rid][name] = tip.data.get(field)
        parent_ids = {
            str(t.parent_record_id) for t in tips.values() if t.parent_record_id
        }
        if not parent_ids:
            break
        parents = {str(p.id): p for p in ctx.get_records(sorted(parent_ids))}
        tips = {
            rid: parents[str(t.parent_record_id)]
            for rid, t in tips.items()
            if t.parent_record_id and str(t.parent_record_id) in parents
        }
        if not tips:
            break
    return out


def _where(lookup: Lookup, context: dict[str, Any]) -> dict[str, Any]:
    resolved: dict[str, Any] = {}
    for field, value in lookup.where.items():
        if isinstance(value, str):
            whole = _PLACEHOLDER.fullmatch(value)
            if whole:
                value = context.get(whole.group(1))
            else:
                value = _PLACEHOLDER.sub(lambda m: str(context.get(m.group(1))), value)
        resolved[field] = value
    return resolved


def _slug(where: dict[str, Any]) -> str:
    """The folder a key's file goes in: a hash of the whole key, so two keys
    never share one however alike they read ("a/b" and "a_b")."""
    return hashlib.sha256(
        json.dumps(where, sort_keys=True, default=str).encode()
    ).hexdigest()[:16]


def _missing(lookup: Lookup, where: dict[str, Any]) -> str:
    cond = " and ".join(f"{k} = {v}" for k, v in where.items())
    return f"no {lookup.from_} record where {cond}"


def resolve_lookups(
    ctx: WorkflowContext,
    records: list[Any],
    contexts: dict[str, dict[str, Any]],
    spec: StepRun,
    work: Path,
    cache: dict[str, Any],
) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """`({record id: {name: path under work}}, {record id: why it is left out})`.
    Each distinct key is fetched once (and kept in `cache`, shared by the groups
    of a run); the file goes where `in/lookup/<name>/<key>/<file>` is under
    `work`. A record whose lookup finds nothing is an error (`missing: fail`) or
    in the second mapping (`missing: skip`)."""
    paths: dict[str, dict[str, str]] = {str(r.id): {} for r in records}
    skipped: dict[str, str] = {}
    for name, lk in spec.lookup.items():
        for r in records:
            rid = str(r.id)
            if rid in skipped:
                continue
            where = _where(lk, contexts.get(rid, {}))
            key = f"{name}:{json.dumps(where, sort_keys=True, default=str)}"
            if key not in cache:
                cache[key] = _fetch(ctx, lk, where, name, work, cache)
            found = cache[key]
            if found is None:
                message = _missing(lk, where)
                if lk.missing == "skip":
                    skipped[rid] = message
                    continue
                raise PluginExecutionError(
                    f"record {rid[:8]}: {message}", kind="lookup_missing"
                )
            paths[rid][name] = found
    return paths, skipped


def _schema_for(ctx: WorkflowContext, lk: Lookup, fields: list[str]) -> str:
    """The kind of record a lookup finds: its `schema`, else the one kind that
    has all the `where` fields and the `file` field."""
    if lk.schema_name:
        return lk.schema_name
    need = {*fields, lk.file}
    fits = [
        s.name
        for s in ctx.list_schemas()
        if need <= {f.name for f in ctx.schema_fields(s.name)}
    ]
    if len(fits) != 1:
        raise PluginExecutionError(
            f"say which kind of record to look up in {lk.from_} (`schema:`): "
            + (
                f"{', '.join(fits)} all fit"
                if fits
                else f"none has {', '.join(sorted(need))}"
            ),
            kind="lookup_schema",
        )
    return fits[0]


def _fetch(
    ctx: WorkflowContext,
    lk: Lookup,
    where: dict[str, Any],
    name: str,
    work: Path,
    cache: dict[str, Any],
) -> str | None:
    if any(v is None for v in where.values()):
        return None
    nodes = [{"field": f, "op": "eq", "value": v} for f, v in where.items()]
    tree = nodes[0] if len(nodes) == 1 else {"and": nodes}
    schema_key = f"schema:{name}"
    if schema_key not in cache:  # once per lookup, not per key
        cache[schema_key] = _schema_for(ctx, lk, list(where))
    # Two matches would mean choosing one by luck: refused, so a lookup names
    # exactly one record.
    found = ctx.find_records(
        lk.from_, schema_name=cache[schema_key], filter_tree=tree, limit=2
    )
    if not found:
        return None
    if len(found) > 1:
        raise PluginExecutionError(
            f"more than one {lk.from_} record where "
            + " and ".join(f"{k} = {v}" for k, v in where.items())
            + ": a lookup must match exactly one",
            kind="lookup_ambiguous",
        )
    ref = found[0].data.get(lk.file)
    if not (isinstance(ref, dict) and "sha256" in ref):
        return None
    rel = Path("in") / "lookup" / name / _slug(where) / Path(ref["filename"]).name
    dest = work / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    ctx.copy_file(ref["sha256"], dest)  # the same bounded fetch as input files
    return rel.as_posix()


def stage_children(
    ctx: WorkflowContext,
    records: list[Any],
    spec: StepRun,
    work: Path,
    budget_bytes: int | None = None,
) -> list[str]:
    """Stage the child records `spec.children` names, and return their ids.

    The children of each record, one page at a time, go to `in/_children.jsonl`
    (`$CIVEX_CHILDREN`, a line each: `{id, schema, parent, fields}`) and are
    forgotten as they are written, so a run holds only their ids. A child's
    files are staged (`in/<id>/<field>/<name>`, as a record's are) only for the
    file fields its `children` entry lists. More than `limit` children of a
    schema, `MAX_CHILDREN` in all, or more file bytes than `budget_bytes` (what
    is left of the step's scratch space) is an error, never a silent cut."""
    ids: list[str] = []
    if not spec.children:
        return ids
    (work / "in").mkdir(parents=True, exist_ok=True)
    used = 0
    with (work / "in" / step_cli.CHILDREN_FILE).open("w") as out:
        for schema, cs in spec.children.items():
            names = {f.name for f in ctx.schema_fields(schema)}
            missing = sorted({*cs.where, *cs.files} - names)
            if missing:
                raise PluginExecutionError(
                    f"children '{schema}': no field {', '.join(missing)}",
                    kind="children_field",
                )
            nodes = [{"field": f, "op": "eq", "value": v} for f, v in cs.where.items()]
            tree = (
                None if not nodes else nodes[0] if len(nodes) == 1 else {"and": nodes}
            )
            found = 0
            for rec in records:
                for page in ctx.stream_children(str(rec.id), schema, tree):
                    for child in page:
                        found += 1
                        if found > cs.limit or len(ids) >= MAX_CHILDREN:
                            raise PluginExecutionError(
                                f"more than {min(cs.limit, MAX_CHILDREN)} "
                                f"'{schema}' children in this run: narrow "
                                "them with `where` (the most is "
                                f"{MAX_CHILDREN})",
                                kind="children_limit",
                            )
                        cid = str(child.id)
                        ids.append(cid)
                        out.write(
                            json.dumps(
                                {
                                    "id": cid,
                                    "schema": child.schema_name,
                                    "parent": str(rec.id),
                                    "fields": child.data,
                                },
                                default=str,
                            )
                            + "\n"
                        )
                        for field in cs.files:
                            ref = child.data.get(field)
                            if not (isinstance(ref, dict) and "sha256" in ref):
                                continue
                            dest = (
                                work / "in" / cid / field / Path(ref["filename"]).name
                            )
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            ctx.copy_file(ref["sha256"], dest)
                            used += dest.stat().st_size
                            if budget_bytes is not None and used > budget_bytes:
                                raise PluginExecutionError(
                                    "the children's files are over the step's scratch "
                                    "space (`needs.resources.scratch`)",
                                    kind="scratch_exceeded",
                                )
    return ids
