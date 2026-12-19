"""The contract every adapter is held to (run per adapter by the tests).

A round trip through a standard may change only what the registry says that
standard loses (`lossy` or `none`), and what the adapter writes must pass the
standard's own validator. Differences are named as registry concepts, so the
registry alone decides what loss is allowed.
"""

from __future__ import annotations

from typing import Any

from civex.domain import design as design_mod
from civex.domain.crosswalk.adapters import Adapter
from civex.domain.crosswalk.registry import Registry


def _ids(design: dict[str, Any]) -> dict[tuple[str, ...], tuple[str, Any]]:
    """Each item's id by its name path, with the concept the id stands for."""
    out: dict[tuple[str, ...], tuple[str, Any]] = {}
    for s in design.get("schemas") or []:
        out[("schema", s.get("name"))] = ("schema.id", s.get("id"))
        for f in s.get("fields") or []:
            out[("field", s.get("name"), f.get("name"))] = ("field.id", f.get("id"))
    for c in design.get("collections") or []:
        out[("collection", c.get("name"))] = ("collection.id", c.get("id"))
    return out


def _schema_attr(attr: str) -> str:
    return "schema.parent_id" if attr == "parent" else f"schema.{attr}"


def design_differences(before: dict[str, Any], after: dict[str, Any]) -> set[str]:
    """The registry concepts that differ between two designs."""
    out: set[str] = set()
    for c in design_mod.compare(before, after):
        if c.kind in ("add", "remove"):
            if c.target == "field":
                item = c.before if c.kind == "remove" else c.after
                out.add(f"field.{(item or {}).get('type')}")
            else:
                out.add(c.target)
        elif c.target == "schema":
            out.add(_schema_attr(c.attr or ""))
        elif c.target == "collection":
            out.add(f"collection.{c.attr}")
        elif c.attr == "type":
            out.add(f"field.{c.before}")
        elif c.attr == "restrictions":
            b, a = c.before or {}, c.after or {}
            dtype = _field_type(before, c.schema, c.field)
            for key in set(b) | set(a):
                if b.get(key) != a.get(key):
                    out.add(f"field.{dtype}.restriction.{key}")
        else:
            out.add(f"field.{c.attr}")
    # `compare` pairs by name when ids are missing, so a lost id is otherwise
    # invisible.
    a_ids = _ids(after)
    for path, (concept, id_) in _ids(before).items():
        if id_ and path in a_ids and a_ids[path][1] != id_:
            out.add(concept)
    return out


def _field_type(design: dict[str, Any], schema: str | None, field: str | None) -> str:
    for s in design.get("schemas") or []:
        if s.get("name") == schema:
            for f in s.get("fields") or []:
                if f.get("name") == field:
                    return str(f.get("type"))
    return "?"


def round_trip_problems(
    adapter: Adapter, registry: Registry, design: dict[str, Any]
) -> list[str]:
    """What breaks the contract when `design` goes through `adapter`."""
    if "design" not in adapter.exports:
        return []
    files = adapter.export("design", design)
    out = [f"{adapter.standard}: invalid output: {p}" for p in adapter.validate(files)]
    if "design" in adapter.imports:
        back = adapter.import_("design", files)
        allowed = registry.lost_in(adapter.standard)
        for concept in sorted(design_differences(design, back) - allowed):
            out.append(
                f"{adapter.standard}: round trip changed {concept}, which the registry does not list as lost"
            )
    return out
