"""The contract every adapter is held to (run per adapter by the tests).

A round trip through a standard may change only what the registry says that
standard loses (`lossy` or `none`), and what the adapter writes must pass the
standard's own validator. Differences are named as registry concepts, so the
registry alone decides what loss is allowed.
"""

from __future__ import annotations

from typing import Any, Literal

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


Change = Literal["missing", "changed"]


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _how(before: Any, after: Any) -> Change:
    return "missing" if _empty(after) and not _empty(before) else "changed"


def design_differences(
    before: dict[str, Any], after: dict[str, Any]
) -> dict[str, Change]:
    """The registry concepts that differ between two designs, each `missing`
    (gone from `after`) or `changed`."""
    out: dict[str, Change] = {}

    def note(concept: str, how: Change) -> None:
        if out.get(concept) != "missing":
            out[concept] = how

    def restrictions(dtype: str, b: dict[str, Any], a: dict[str, Any]) -> None:
        for key in set(b) | set(a):
            if b.get(key) != a.get(key):
                note(f"field.{dtype}.restriction.{key}", _how(b.get(key), a.get(key)))

    for c in design_mod.compare(before, after):
        if c.kind in ("add", "remove"):
            how: Change = "missing" if c.kind == "remove" else "changed"
            if c.target == "field":
                item = c.before if c.kind == "remove" else c.after
                note(f"field.{(item or {}).get('type')}", how)
            else:
                note(c.target, how)
        elif c.target == "schema":
            note(_schema_attr(c.attr or ""), _how(c.before, c.after))
        elif c.target == "collection":
            note(f"collection.{c.attr}", _how(c.before, c.after))
        elif c.attr == "type":
            # `compare` reports only the type; what else the field lost
            # (label, rules, ...) is the old type's, so look at it here.
            note(f"field.{c.before}", "changed")
            b = _field(before, c.schema, c.field) or {}
            a = _field(after, c.schema, c.field, b.get("id")) or {}
            for attr in ("label", "required", "default_value"):
                bv, av = b.get(attr), a.get(attr)
                if attr == "required":
                    bv, av = bool(bv), bool(av)
                if bv != av:
                    note(f"field.{attr}", _how(bv, av))
            restrictions(
                str(c.before), b.get("restrictions") or {}, a.get("restrictions") or {}
            )
        elif c.attr == "restrictions":
            dtype = str((_field(before, c.schema, c.field) or {}).get("type"))
            restrictions(dtype, c.before or {}, c.after or {})
        else:
            note(f"field.{c.attr}", _how(c.before, c.after))
    # `compare` pairs by name when ids are missing, so a lost id is otherwise
    # invisible.
    a_ids = _ids(after)
    for path, (concept, id_) in _ids(before).items():
        if id_ and path in a_ids and a_ids[path][1] != id_:
            note(concept, _how(id_, a_ids[path][1]))
    return out


def _field(
    design: dict[str, Any], schema: str | None, name: str | None, id_: Any = None
) -> dict[str, Any] | None:
    for s in design.get("schemas") or []:
        if s.get("name") == schema:
            fields = s.get("fields") or []
            if id_:
                found = next((f for f in fields if f.get("id") == id_), None)
                if found is not None:
                    return dict(found)
            return next((dict(f) for f in fields if f.get("name") == name), None)
    return None


def round_trip_problems(
    adapter: Adapter, registry: Registry, design: dict[str, Any]
) -> list[str]:
    """What breaks the contract when `design` goes through `adapter`: output
    the standard's validator refuses, a concept changed that the registry
    does not grade `lossy` or `none`, or one gone that it does not grade
    `none`."""
    if "design" not in adapter.exports:
        return []
    files = adapter.export("design", design)
    out = [f"{adapter.standard}: invalid output: {p}" for p in adapter.validate(files)]
    if "design" in adapter.imports:
        back = adapter.import_("design", files)
        cells = registry.by_standard(adapter.standard)
        for concept, how in sorted(design_differences(design, back).items()):
            cell = cells.get(concept)
            grade = cell.grade if cell else None
            if how == "missing" and grade != "none":
                out.append(
                    f"{adapter.standard}: round trip lost {concept}, which the registry does not grade none"
                )
            elif how == "changed" and grade not in ("lossy", "none"):
                out.append(
                    f"{adapter.standard}: round trip changed {concept}, which the registry does not list as lost"
                )
    return out
