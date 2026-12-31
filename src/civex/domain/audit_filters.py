"""Filtering history with the same filter tree as records and runs.

The wire format and parsing are `domain/filters.py`'s: AND/OR groups of
`{"field", "op", "value"}`. Only the fields differ: a change's are the ones
declared here, once, for the repository that applies them and the UI that
builds the filter (`GET /audit/filter-fields`). A leaf naming a `schema` is
refused, as it is for runs.
"""

from __future__ import annotations

from typing import Any

from civex.domain.filters import FilterNode
from civex.domain.run_filters import RunField as AuditField, parse_given

KINDS = [
    "record",
    "schema",
    "field",
    "dataset",
    "view",
    "dashboard",
    "note",
    "release",
    "citation",
]
CHANGES = ["create", "update", "delete", "restore", "purge"]
# How a change came about: on its own, or as part of a batch of this kind.
HOWS = [
    "single",
    "import",
    "delete",
    "restore",
    "purge",
    "move",
    "edit",
    "workflow",
    "undo",
]
# Where the record a change is about is now.
NOWS = ["live", "deleted", "gone"]

_CHOICE_OPS = ["eq", "ne", "in"]
_DATE_OPS = ["gt", "gte", "lt", "lte"]

AUDIT_FIELDS: list[AuditField] = [
    AuditField("when", "When", "datetime", "When it happened.", None, _DATE_OPS),
    AuditField("kind", "Kind", "enum", "What it was done to.", KINDS, _CHOICE_OPS),
    AuditField("change", "Change", "enum", "What was done.", CHANGES, _CHOICE_OPS),
    AuditField(
        "how",
        "How",
        "enum",
        "On its own, or as part of an import, a delete, a restore, a move, an "
        "edit of many records, a workflow run or an undo.",
        HOWS,
        _CHOICE_OPS,
    ),
    AuditField(
        "collection",
        "Collection",
        "string",
        "The collection it was in, including records since deleted.",
        None,
        _CHOICE_OPS,
    ),
    AuditField(
        "schema",
        "Schema",
        "string",
        "The schema: changes to the schema itself, to its fields, and to records "
        "of that type (not of schemas that inherit from it).",
        None,
        _CHOICE_OPS,
    ),
    AuditField(
        "under",
        "Under record",
        "string",
        "A record, and everything beneath it or naming it, deleted or not.",
        None,
        ["eq"],
    ),
    AuditField(
        "now",
        "Now",
        "enum",
        "Where the record is now: live, deleted (restorable) or gone for good.",
        NOWS,
        _CHOICE_OPS,
    ),
]


def parse_audit_filter(given: Any) -> FilterNode | None:
    return parse_given(given, "history", AUDIT_FIELDS)
