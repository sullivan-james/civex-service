"""A project's design, and what changes between two versions of one.

A design is what a structure-only bundle carries: the schemas (kinds of
record) with their fields, rules and display settings, and the collections.
As a plain document it is::

    {"schemas": [{"id", "name", "label", "description", "term", "parent",
                  "display_template", "unique_keys", "charts",
                  "fields": [{"id", "name", "label", "description", "term",
                              "type", "required", "restrictions",
                              "default_value"}]}],
     "collections": [{"id", "name", "description", "scope", "timezone"}]}

`id`s are optional: two versions of one project's design match schemas,
fields and collections by id (so a rename is a rename), and anything without
an id on both sides is matched by name.

`compare(base, wanted)` lists what turns `base` into `wanted`, each change
classified:

* **safe** -- nothing held can stop fitting: a new field, schema or
  collection, a rule loosened, a label, description, term, name or display
  setting changed;
* **harmful** -- records held could stop fitting, or values be hidden: a
  field removed or its type changed, a rule tightened, a field newly
  required, a new uniqueness rule, a schema or collection removed. Anything
  this module does not recognise is harmful (fail closed).

Applying a change to a project is `DesignService.apply`; `advance` gives the
design `base` becomes once some of the changes are applied, so a project that
follows another can remember which version of it it is at.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any, Literal

from civex.domain import units
from civex.domain.dtos import SchemaDTO
from civex.domain.field_descriptors import FIELD_TYPES, restriction_keys

Design = dict[str, Any]

Kind = Literal["add", "remove", "rename", "change"]
Target = Literal["schema", "field", "collection"]

# How a change to one restriction is judged. Every restriction key civex has
# must be listed (a test checks): a new key nobody classified would be judged
# by guesswork.
#   allowed  a list of what is allowed: removing an item tightens
#   upper    an upper bound: lowering it (or adding one) tightens
#   lower    a lower bound: raising it (or adding one) tightens
#   exact    any change can make a value held stop fitting
#   fixed    what the values held mean: judged together by
#            `units.unit_changes` (the unit lock refuses a change while values
#            are held)
#   neutral  not a rule on values held (how they are filled or shown)
RestrictionRule = Literal["allowed", "upper", "lower", "exact", "fixed", "neutral"]
RESTRICTION_RULES: dict[str, RestrictionRule] = {
    "choices": "allowed",
    "accept": "allowed",
    "geometry_types": "allowed",
    "max": "upper",
    "max_length": "upper",
    "max_size": "upper",
    "min": "lower",
    "bbox": "exact",
    "schema": "exact",
    "precision": "exact",
    "timezone": "exact",
    "unit": "fixed",
    "unit_code": "fixed",
    "from_filename": "neutral",
    "filename_template": "neutral",
    "upload_to_host": "neutral",
    "expression": "neutral",
    "result": "neutral",
    "decimals": "neutral",
}

_FIELD_ATTRS = (
    "label",
    "description",
    "term",
    "default_value",
    "required",
    "restrictions",
)
_SCHEMA_DISPLAY = ("label", "description", "term", "display_template", "charts")
_COLLECTION_SAFE = ("description",)
_COLLECTION_HARMFUL = ("scope", "timezone")


@dataclass
class DesignChange:
    """One difference between two designs. `key` names it for `apply`;
    `schema`/`field`/`collection` are the names in `base` (in `wanted` for
    something added). `records` is how many records held could be affected
    (set by `DesignService.changes` for harmful changes; None: not counted).
    `applicable` is False for a change that can't be applied to a project
    here (`reason` says why)."""

    key: str
    kind: Kind
    target: Target
    safe: bool
    reason: str
    schema: str | None = None
    field: str | None = None
    collection: str | None = None
    attr: str | None = None
    before: Any = None
    after: Any = None
    applicable: bool = True
    records: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ref(item: dict[str, Any]) -> str:
    return str(item.get("id") or item["name"])


def _pair(
    base: list[dict[str, Any]], wanted: list[dict[str, Any]]
) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Pairs (by id where both sides have one, then by name), base-only,
    wanted-only."""
    pairs: list[tuple[dict, dict]] = []
    w_by_id = {str(w["id"]): w for w in wanted if w.get("id")}
    used: set[int] = set()
    left: list[dict] = []
    for b in base:
        w = w_by_id.get(str(b.get("id"))) if b.get("id") else None
        if w is not None and id(w) not in used:
            pairs.append((b, w))
            used.add(id(w))
        else:
            left.append(b)
    w_by_name = {w["name"]: w for w in wanted if id(w) not in used}
    gone: list[dict] = []
    for b in left:
        w = w_by_name.get(b["name"])
        # An item with an id on both sides that differ is a different item,
        # even under the same name (removed, and another one added).
        if w is not None and not (b.get("id") and w.get("id")):
            pairs.append((b, w))
            used.add(id(w))
        else:
            gone.append(b)
    added = [w for w in wanted if id(w) not in used]
    return pairs, gone, added


def _same(a: Any, b: Any) -> bool:
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(
        b, sort_keys=True, default=str
    )


def _label_of(key: str) -> str:
    for d in FIELD_TYPES.values():
        for r in d.restrictions:
            if r.key == key:
                return r.label
    return key


def restriction_change(
    before: dict[str, Any] | None, after: dict[str, Any] | None
) -> tuple[bool, str]:
    """Whether going from `before` to `after` restrictions is safe for the
    values held, and a reason in plain words (the first tightening found, or
    what loosened)."""
    before, after = before or {}, after or {}
    tightened: list[str] = []
    if units.unit_changes(before, after):
        # The one rule for the unit keys (`units.unit_changes`).
        was, now = units.unit_of(before), units.unit_of(after)
        i = 0 if was[0] != now[0] else 1  # the symbol, else the code
        tightened.append(
            f"{'Unit' if i == 0 else 'UCUM code'}: "
            f"{_show(was[i]) if was[i] else 'none'} to "
            f"{_show(now[i]) if now[i] else 'none'}, nothing converted"
        )
    for key in sorted(set(before) | set(after)):
        b, a = before.get(key), after.get(key)
        if _same(b, a):
            continue
        rule = RESTRICTION_RULES.get(key, "exact")
        label = _label_of(key)
        if rule == "neutral":
            continue
        if rule == "fixed":
            continue  # judged above, as a whole
        if a is None:
            continue  # a rule dropped takes nothing away
        if b is None:
            tightened.append(f"new rule: {label} {_show(a)}")
            continue
        if rule == "allowed":
            dropped = [x for x in _items(b) if x not in _items(a)]
            if dropped:
                tightened.append(
                    f"{label}: no longer allows " + ", ".join(_show(x) for x in dropped)
                )
        elif rule in ("upper", "lower"):
            try:
                tighter = a < b if rule == "upper" else a > b
            except TypeError:
                tighter = True
            if tighter:
                tightened.append(f"{label}: {_show(b)} to {_show(a)}")
        else:
            tightened.append(f"{label}: {_show(b)} to {_show(a)}")
    if tightened:
        return False, "Rule tightened (" + "; ".join(tightened) + ")"
    return True, "Rule loosened or display changed"


def _items(v: Any) -> list[Any]:
    return list(v) if isinstance(v, list | tuple) else [v]


def _show(v: Any) -> str:
    if isinstance(v, str):
        return f"'{v}'"
    return json.dumps(v, default=str)


_SCHEMA_DEFAULTS: dict[str, Any] = {
    "label": None,
    "description": None,
    "term": None,
    "parent": None,
    "display_template": None,
    "unique_keys": [],
    "charts": [],
    "fields": [],
}
_FIELD_DEFAULTS: dict[str, Any] = {
    "label": None,
    "description": None,
    "term": None,
    "required": False,
    "restrictions": {},
    "default_value": None,
}
_COLLECTION_DEFAULTS: dict[str, Any] = {
    "description": None,
    "scope": "local",
    "timezone": None,
}


def normalise(design: Design) -> Design:
    """`design` with every attribute it leaves out (or sets to nothing) as
    civex makes it by default, so a short document compares as meant."""

    def fill(item: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
        out = dict(item)
        for k, v in defaults.items():
            if out.get(k) is None or (out.get(k) == "" and v is None):
                out[k] = copy.deepcopy(v)
        return out

    return {
        "schemas": [
            fill(s, _SCHEMA_DEFAULTS)
            | {"fields": [fill(f, _FIELD_DEFAULTS) for f in s.get("fields") or []]}
            for s in design.get("schemas") or []
        ],
        "collections": [
            fill(c, _COLLECTION_DEFAULTS) for c in design.get("collections") or []
        ],
    }


def compare(base: Design, wanted: Design) -> list[DesignChange]:
    """What turns `base` into `wanted`, each change classified."""
    base, wanted = normalise(base), normalise(wanted)
    out: list[DesignChange] = []
    b_schemas = list(base.get("schemas") or [])
    w_schemas = list(wanted.get("schemas") or [])
    pairs, gone, added = _pair(b_schemas, w_schemas)
    renamed = {b["name"]: w["name"] for b, w in pairs}
    for w in added:
        # A new schema holds no records yet: nothing can stop fitting.
        out.append(
            DesignChange(
                key=f"schema+:{_ref(w)}",
                kind="add",
                target="schema",
                schema=w["name"],
                after=w,
                safe=True,
                reason="New schema",
            )
        )
    for b in gone:
        out.append(
            DesignChange(
                key=f"schema-:{_ref(b)}",
                kind="remove",
                target="schema",
                schema=b["name"],
                before=b,
                safe=False,
                reason="Schema removed",
            )
        )
    for b, w in pairs:
        out.extend(_compare_schema(b, w, renamed))
    out.extend(_compare_collections(base, wanted))
    return out


def _compare_schema(
    b: dict[str, Any], w: dict[str, Any], renamed: dict[str, str]
) -> list[DesignChange]:
    out: list[DesignChange] = []
    sref, sname = _ref(b), b["name"]

    def change(attr: str, safe: bool, reason: str, applicable: bool = True) -> None:
        out.append(
            DesignChange(
                key=f"schema:{sref}:{attr}",
                kind="rename" if attr == "name" else "change",
                target="schema",
                schema=sname,
                attr=attr,
                before=b.get(attr),
                after=w.get(attr),
                safe=safe,
                reason=reason,
                applicable=applicable,
            )
        )

    if b["name"] != w["name"]:
        change("name", True, "Schema renamed")
    for attr in _SCHEMA_DISPLAY:
        if not _same(b.get(attr), w.get(attr)):
            change(attr, True, "Display changed")
    parent = b.get("parent")
    if renamed.get(parent or "", parent) != w.get("parent"):
        change(
            "parent",
            False,
            "Moved under another schema: this can't be applied to a copy yet",
            applicable=False,
        )
    fpairs, fgone, fadded = _pair(
        list(b.get("fields") or []), list(w.get("fields") or [])
    )
    frenamed = {bf["name"]: wf["name"] for bf, wf in fpairs}
    keys_before = {
        tuple(frenamed.get(n, n) for n in k) for k in b.get("unique_keys") or []
    }
    keys_after = {tuple(k) for k in w.get("unique_keys") or []}
    if keys_before != keys_after:
        new = keys_after - keys_before
        if new:
            change(
                "unique_keys",
                False,
                "New uniqueness rule: no two records may share "
                + "; ".join(" + ".join(k) for k in sorted(new)),
            )
        else:
            change("unique_keys", True, "Uniqueness rule removed")
    for wf in fadded:
        required = bool(wf.get("required"))
        out.append(
            DesignChange(
                key=f"field+:{sref}:{_ref(wf)}",
                kind="add",
                target="field",
                schema=sname,
                field=wf["name"],
                after=wf,
                safe=not required,
                reason="New required field" if required else "New field",
            )
        )
    for bf in fgone:
        out.append(
            DesignChange(
                key=f"field-:{sref}:{_ref(bf)}",
                kind="remove",
                target="field",
                schema=sname,
                field=bf["name"],
                before=bf,
                safe=False,
                reason="Field removed: its values are hidden here, not deleted "
                "(they can be restored)",
            )
        )
    for bf, wf in fpairs:
        out.extend(_compare_field(sref, sname, bf, wf, renamed))
    return out


def _compare_field(
    sref: str,
    sname: str,
    b: dict[str, Any],
    w: dict[str, Any],
    renamed: dict[str, str] | None = None,
) -> list[DesignChange]:
    out: list[DesignChange] = []
    fref = _ref(b)
    # A reference to a schema that was renamed points at the same schema.
    b = _retargeted(b, renamed or {})

    def change(attr: str, safe: bool, reason: str) -> None:
        out.append(
            DesignChange(
                key=f"field:{sref}:{fref}:{attr}",
                kind="rename" if attr == "name" else "change",
                target="field",
                schema=sname,
                field=b["name"],
                attr=attr,
                before=b.get(attr),
                after=w.get(attr),
                safe=safe,
                reason=reason,
            )
        )

    if b["name"] != w["name"]:
        change("name", True, "Field renamed")
    if b.get("type") != w.get("type"):
        # One change: the field is replaced by one of the new type, with
        # everything else it now has.
        out.append(
            DesignChange(
                key=f"field:{sref}:{fref}:type",
                kind="change",
                target="field",
                schema=sname,
                field=b["name"],
                attr="type",
                before=b.get("type"),
                after=w.get("type"),
                safe=False,
                reason=f"Type changed from {b.get('type')} to {w.get('type')}: "
                "the old values are hidden here, not deleted (they can be "
                "restored), and the field starts empty",
            )
        )
        return out
    if not _same(b.get("label"), w.get("label")):
        change("label", True, "Label changed")
    if not _same(b.get("description"), w.get("description")):
        change("description", True, "Description changed")
    if not _same(b.get("term"), w.get("term")):
        change("term", True, "Term changed")
    if not _same(b.get("default_value"), w.get("default_value")):
        change("default_value", True, "Default for new records changed")
    if bool(b.get("required")) != bool(w.get("required")):
        if w.get("required"):
            change("required", False, "Now required")
        else:
            change("required", True, "No longer required")
    if not _same(b.get("restrictions") or {}, w.get("restrictions") or {}):
        safe, reason = restriction_change(b.get("restrictions"), w.get("restrictions"))
        change("restrictions", safe, reason)
    return out


def _retargeted(f: dict[str, Any], renamed: dict[str, str]) -> dict[str, Any]:
    """`f` with a reference's target schema under its new name."""
    target = (f.get("restrictions") or {}).get("schema")
    if not isinstance(target, str) or target not in renamed:
        return f
    return f | {"restrictions": {**f["restrictions"], "schema": renamed[target]}}


def _compare_collections(base: Design, wanted: Design) -> list[DesignChange]:
    out: list[DesignChange] = []
    pairs, gone, added = _pair(
        list(base.get("collections") or []), list(wanted.get("collections") or [])
    )
    for w in added:
        out.append(
            DesignChange(
                key=f"collection+:{_ref(w)}",
                kind="add",
                target="collection",
                collection=w["name"],
                after=w,
                safe=True,
                reason="New collection",
            )
        )
    for b in gone:
        out.append(
            DesignChange(
                key=f"collection-:{_ref(b)}",
                kind="remove",
                target="collection",
                collection=b["name"],
                before=b,
                safe=False,
                reason="Collection removed",
            )
        )
    for b, w in pairs:
        cref = _ref(b)
        for attr, safe, reason in (
            ("name", True, "Collection renamed"),
            *((a, True, "Description changed") for a in _COLLECTION_SAFE),
            ("scope", False, "Changes which collections may use its records"),
            ("timezone", False, "Changes how times in it are read"),
        ):
            if not _same(b.get(attr), w.get(attr)):
                out.append(
                    DesignChange(
                        key=f"collection:{cref}:{attr}",
                        kind="rename" if attr == "name" else "change",
                        target="collection",
                        collection=b["name"],
                        attr=attr,
                        before=b.get(attr),
                        after=w.get(attr),
                        safe=safe,
                        reason=reason,
                    )
                )
    return out


def advance(base: Design, wanted: Design, applied: Iterable[str]) -> Design:
    """The design `base` becomes once the changes named by `applied` (keys
    of `compare(base, wanted)`) are made: what a project that follows
    `wanted`'s project now matches."""
    keys = set(applied)
    out = copy.deepcopy(base)
    out.setdefault("schemas", [])
    out.setdefault("collections", [])
    w_schemas = {_ref(s): s for s in wanted.get("schemas") or []}
    w_cols = {_ref(c): c for c in wanted.get("collections") or []}
    renames: list[DesignChange] = []
    for c in compare(base, wanted):
        if c.key not in keys:
            continue
        if c.kind == "rename":
            renames.append(c)  # last: everything else finds items by base name
            continue
        _advance_one(out, c, w_schemas, w_cols)
    for c in renames:
        _advance_one(out, c, w_schemas, w_cols)
        _carry_rename(out, c)
    return out


def _carry_rename(out: Design, c: DesignChange) -> None:
    """Everything in `out` that names what `c` renamed, under the new name:
    a schema's children and the references to it, a field's uniqueness
    rules (what civex itself rewrites when a project renames them)."""
    old, new = c.before, c.after
    if c.target == "schema":
        for s in out["schemas"]:
            if s.get("parent") == old:
                s["parent"] = new
            for f in s.get("fields") or []:
                r = f.get("restrictions") or {}
                if r.get("schema") == old:
                    f["restrictions"] = {**r, "schema": new}
    elif c.target == "field":
        _, _, rest = c.key.partition(":")
        s = _find(out["schemas"], rest.split(":")[0])
        if s is not None:
            s["unique_keys"] = [
                [new if n == old else n for n in k] for k in s.get("unique_keys") or []
            ]


def _find(items: list[dict[str, Any]], ref: str) -> dict[str, Any] | None:
    return next((i for i in items if _ref(i) == ref), None)


def _advance_one(
    out: Design,
    c: DesignChange,
    w_schemas: dict[str, dict[str, Any]],
    w_cols: dict[str, dict[str, Any]],
) -> None:
    head, _, rest = c.key.partition(":")
    parts = rest.split(":")
    if head == "schema+":
        out["schemas"].append(copy.deepcopy(c.after))
    elif head == "schema-":
        out["schemas"] = [s for s in out["schemas"] if _ref(s) != parts[0]]
    elif head == "collection+":
        out["collections"].append(copy.deepcopy(c.after))
    elif head == "collection-":
        out["collections"] = [x for x in out["collections"] if _ref(x) != parts[0]]
    elif head == "collection":
        col = _find(out["collections"], parts[0])
        if col is not None:
            col[parts[1]] = copy.deepcopy(c.after)
    elif head == "schema":
        s = _find(out["schemas"], parts[0])
        if s is not None:
            s[parts[1]] = copy.deepcopy(c.after)
    elif head in ("field+", "field-", "field"):
        s = _find(out["schemas"], parts[0])
        if s is None:
            return
        fields = s.setdefault("fields", [])
        if head == "field+":
            fields.append(copy.deepcopy(c.after))
        elif head == "field-":
            s["fields"] = [f for f in fields if _ref(f) != parts[1]]
        else:
            f = _find(fields, parts[1])
            if f is None:
                return
            if parts[2] == "type":
                # The field as the wanted design has it, whole.
                w = w_schemas.get(parts[0])
                wf = _find(list((w or {}).get("fields") or []), parts[1]) if w else None
                if wf is None and w is not None:
                    wf = next(
                        (x for x in w.get("fields") or [] if x["name"] == f["name"]),
                        None,
                    )
                if wf is not None:
                    f.clear()
                    f.update(copy.deepcopy(wf))
            else:
                f[parts[2]] = copy.deepcopy(c.after)


def unclassified_restrictions() -> set[str]:
    """Restriction keys civex has that `RESTRICTION_RULES` does not judge."""
    every: set[str] = set()
    for keys in restriction_keys().values():
        every |= keys
    return every - set(RESTRICTION_RULES)


def schemas_written(schemas: list[SchemaDTO]) -> list[dict[str, Any]]:
    """Kinds as a design and a bundle hold them, with ids."""
    names = {s.id: s.name for s in schemas}
    return [
        {
            "id": str(s.id),
            "name": s.name,
            "label": s.label,
            "description": s.description,
            "term": s.term,
            "parent": names.get(s.parent_id) if s.parent_id else None,
            "display_template": s.display_template,
            "unique_keys": s.unique_key_names,
            "charts": s.charts,
            "fields": [
                {
                    "id": str(f.id),
                    "name": f.name,
                    "label": f.label,
                    "description": f.description,
                    "term": f.term,
                    "type": f.dtype,
                    "required": f.required,
                    "restrictions": f.restrictions,
                    "default_value": f.default_value,
                }
                for f in s.fields
            ],
        }
        for s in schemas
    ]
