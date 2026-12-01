"""What a step may ask of the project's records: one table.

Each function is an entry in `HOST_API`: its name, the permission action it
needs (`domain.permissions`), and the call itself, made against the run's
`WorkflowContext` (whose services ask the project's own `Permissions`, so a step
can never do what the person running it may not). A step's `needs.capabilities`
lists the actions (`read`, `write_records`, `delete`) or single function names
it may use; `granted()` works out the set. The step command line (`civex
records ...`) gates its verbs on it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from civex.domain.exceptions import CapabilityDeniedError, StepExecutionError
from civex.domain.permissions import DELETE, READ, WRITE_RECORDS
from civex.workflows.workflow_context import WorkflowContext

#: The permission actions a step may be granted. Changing the project's
#: structure or its members is not something a workflow step does.
STEP_ACTIONS = (READ, WRITE_RECORDS, DELETE)

Call = Callable[[WorkflowContext, dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class HostFn:
    name: str
    #: The permission action it needs; None needs no grant.
    action: str | None
    call: Call
    description: str


def _record(dto: Any) -> dict[str, Any]:
    return dto.to_dict()


def _schema(ctx: WorkflowContext, dto: Any) -> dict[str, Any]:
    """A schema as a plugin sees it: with its live fields, inherited ones
    included, so a plugin can tell a field's type."""
    fields = [f.to_dict() for f in ctx.schema_fields(dto.name)]
    return {**dto.to_dict(), "fields": fields}


def _delete_record(ctx: WorkflowContext, args: dict[str, Any]) -> dict[str, Any]:
    ctx.delete_record(args["record_id"])
    return {}


_FNS = [
    HostFn(
        "get_context_record",
        READ,
        lambda ctx, a: {"record": _record(ctx.get_context_record())},
        "The record the run is for.",
    ),
    HostFn(
        "get_context_dataset",
        READ,
        lambda ctx, a: {"dataset": ctx.get_context_dataset().to_dict()},
        "The collection the run's record is in.",
    ),
    HostFn(
        "get_record",
        READ,
        lambda ctx, a: {"record": _record(ctx.get_record(a["record_id"]))},
        "Any record, by id.",
    ),
    HostFn(
        "find_records",
        READ,
        lambda ctx, a: {
            "records": [
                _record(r)
                for r in ctx.find_records(
                    a["dataset_name"],
                    schema_name=a.get("schema_name"),
                    parent_record_id=a.get("parent_record_id"),
                    filters=a.get("filters"),
                    filter_tree=a.get("filter_tree"),
                    search=a.get("search"),
                    limit=a.get("limit", 50),
                    offset=a.get("offset", 0),
                )
            ]
        },
        "Records in a collection, filtered (`filters` as `field=value` text, "
        "or `filter_tree`, the explorer's typed filter).",
    ),
    HostFn(
        "get_schema",
        READ,
        lambda ctx, a: {"schema": _schema(ctx, ctx.get_schema(a["name"]))},
        "A kind of record, with its fields.",
    ),
    HostFn(
        "list_schemas",
        READ,
        lambda ctx, a: {"schemas": [_schema(ctx, x) for x in ctx.list_schemas()]},
        "Every kind of record.",
    ),
    HostFn(
        "get_collection",
        READ,
        lambda ctx, a: {"collection": ctx.get_collection(a["name"]).to_dict()},
        "A collection, by name.",
    ),
    HostFn(
        "list_collections",
        READ,
        lambda ctx, a: {"collections": [c.to_dict() for c in ctx.list_collections()]},
        "Every collection.",
    ),
    HostFn(
        "create_record",
        WRITE_RECORDS,
        lambda ctx, a: _record(
            ctx.create_record(
                a["dataset_name"],
                a["schema_name"],
                a["data"],
                context_record_id=a.get("context_record_id"),
            )
        ),
        "Add a record (inside the run's record unless told otherwise).",
    ),
    HostFn(
        "update_record",
        WRITE_RECORDS,
        lambda ctx, a: _record(ctx.update_record(a["record_id"], a["data"])),
        "Replace a record's values with these (fields left out are cleared).",
    ),
    HostFn(
        "patch_record",
        WRITE_RECORDS,
        lambda ctx, a: {
            "record": _record(ctx.patch_record(a["record_id"], a["fields"]))
        },
        "Change only these fields of a record; nothing is written when they "
        "already hold these values.",
    ),
    HostFn(
        "delete_record",
        DELETE,
        _delete_record,
        "Delete a record (it can be restored from Activity).",
    ),
]

HOST_API: dict[str, HostFn] = {fn.name: fn for fn in _FNS}


def granted(capabilities: Iterable[str]) -> frozenset[str]:
    """The functions a step with these `capabilities` may call: every one
    needing an action it lists, plus each it names. Functions needing no grant
    are always included."""
    listed = set(capabilities)
    return frozenset(
        fn.name
        for fn in _FNS
        if fn.action is None or fn.name in listed or fn.action in listed
    )


def unknown_capabilities(capabilities: Iterable[str]) -> list[str]:
    """Those of `capabilities` that are neither an action nor a function (a
    typo, or a function this civex doesn't have)."""
    return [c for c in capabilities if c not in STEP_ACTIONS and c not in HOST_API]


def dispatch(
    ctx: WorkflowContext, allowed: frozenset[str], name: str, args: dict[str, Any]
) -> dict[str, Any]:
    """Call `name` for a step allowed `allowed` (from `granted`). Raises
    CapabilityDeniedError when it isn't, StepExecutionError for a name this
    civex doesn't know."""
    fn = HOST_API.get(name)
    if fn is None:
        raise StepExecutionError(f"unknown host function '{name}'")
    if name not in allowed:
        raise CapabilityDeniedError(name, fn.action)
    return fn.call(ctx, args)
