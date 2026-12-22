"""Comparing two versions of a design: every change classified safe or
harmful, renames told apart from a removal plus an addition, and `advance`
giving the design a follower is at once some changes are made."""

from __future__ import annotations

import copy

from civex.domain import design as d


def _design() -> d.Design:
    return {
        "schemas": [
            {
                "id": "s1",
                "name": "sample",
                "label": "Sample",
                "description": None,
                "parent": None,
                "display_template": "{code}",
                "unique_keys": [],
                "charts": [],
                "fields": [
                    {
                        "id": "f1",
                        "name": "code",
                        "label": None,
                        "type": "string",
                        "required": True,
                        "restrictions": {},
                        "default_value": None,
                    },
                    {
                        "id": "f2",
                        "name": "depth",
                        "label": None,
                        "type": "float",
                        "required": False,
                        "restrictions": {"min": 0, "max": 100, "unit": "m"},
                        "default_value": None,
                    },
                    {
                        "id": "f3",
                        "name": "kind",
                        "label": None,
                        "type": "string",
                        "required": False,
                        "restrictions": {"choices": ["a", "b"]},
                        "default_value": None,
                    },
                ],
            }
        ],
        "collections": [
            {
                "id": "c1",
                "name": "field",
                "description": None,
                "scope": "local",
                "timezone": None,
            }
        ],
    }


def _field(design: d.Design, name: str) -> dict:
    return next(f for f in design["schemas"][0]["fields"] if f["name"] == name)


def _by_key(changes: list[d.DesignChange]) -> dict[str, d.DesignChange]:
    return {c.key: c for c in changes}


def test_every_restriction_key_is_classified() -> None:
    assert d.unclassified_restrictions() == set()


def test_no_change_no_changes() -> None:
    assert d.compare(_design(), copy.deepcopy(_design())) == []


def test_additions_are_safe_a_required_one_is_not() -> None:
    wanted = _design()
    wanted["schemas"][0]["fields"].append(
        {
            "id": "f9",
            "name": "note",
            "type": "string",
            "required": False,
            "restrictions": {},
        }
    )
    wanted["schemas"][0]["fields"].append(
        {
            "id": "f8",
            "name": "site",
            "type": "string",
            "required": True,
            "restrictions": {},
        }
    )
    wanted["schemas"].append({"id": "s2", "name": "site", "fields": []})
    wanted["collections"].append({"id": "c2", "name": "lab"})
    found = _by_key(d.compare(_design(), wanted))
    assert found["field+:s1:f9"].safe
    assert (
        not found["field+:s1:f8"].safe
        and found["field+:s1:f8"].reason == "New required field"
    )
    assert found["schema+:s2"].safe
    assert found["collection+:c2"].safe


def test_removals_and_type_changes_are_harmful() -> None:
    wanted = _design()
    wanted["schemas"][0]["fields"] = [
        f for f in wanted["schemas"][0]["fields"] if f["name"] != "kind"
    ]
    _field(wanted, "code")["type"] = "integer"
    wanted["collections"] = []
    found = _by_key(d.compare(_design(), wanted))
    assert not found["field-:s1:f3"].safe
    assert "hidden" in found["field-:s1:f3"].reason
    assert not found["field:s1:f1:type"].safe
    assert not found["collection-:c1"].safe
    # A type change is one change: nothing else is said about that field.
    assert [k for k in found if k.startswith("field:s1:f1:")] == ["field:s1:f1:type"]


def test_rules_tightened_or_loosened() -> None:
    tighter = _design()
    _field(tighter, "depth")["restrictions"] = {"min": 0, "max": 50, "unit": "m"}
    _field(tighter, "kind")["restrictions"] = {"choices": ["a"]}
    _field(tighter, "code")["restrictions"] = {"max_length": 10}
    found = _by_key(d.compare(_design(), tighter))
    for key in (
        "field:s1:f2:restrictions",
        "field:s1:f3:restrictions",
        "field:s1:f1:restrictions",
    ):
        assert not found[key].safe, key
    assert "no longer allows 'b'" in found["field:s1:f3:restrictions"].reason

    looser = _design()
    _field(looser, "depth")["restrictions"] = {"min": -10, "unit": "m"}
    _field(looser, "kind")["restrictions"] = {"choices": ["a", "b", "c"]}
    _field(looser, "code")["required"] = False
    found = _by_key(d.compare(_design(), looser))
    assert all(c.safe for c in found.values()), [
        c.reason for c in found.values() if not c.safe
    ]

    unit = _design()
    _field(unit, "depth")["restrictions"] = {"min": 0, "max": 100, "unit": "cm"}
    (changed,) = d.compare(_design(), unit)
    assert not changed.safe
    # A unit difference is a clash, and says the values are not converted.
    assert "Unit: 'm' to 'cm', nothing converted" in changed.reason


def test_newly_required_and_new_unique_rule_are_harmful() -> None:
    wanted = _design()
    _field(wanted, "depth")["required"] = True
    wanted["schemas"][0]["unique_keys"] = [["code"]]
    found = _by_key(d.compare(_design(), wanted))
    assert not found["field:s1:f2:required"].safe
    assert not found["schema:s1:unique_keys"].safe


def test_a_rename_by_id_is_a_rename() -> None:
    wanted = _design()
    _field(wanted, "depth")["name"] = "depth_m"
    wanted["schemas"][0]["name"] = "specimen"
    wanted["schemas"][0]["label"] = "Specimen"
    wanted["collections"][0]["name"] = "fieldwork"
    found = _by_key(d.compare(_design(), wanted))
    assert set(found) == {
        "field:s1:f2:name",
        "schema:s1:name",
        "schema:s1:label",
        "collection:c1:name",
    }
    assert all(c.safe for c in found.values())


def test_without_ids_names_match() -> None:
    def strip(design: d.Design) -> d.Design:
        out = copy.deepcopy(design)
        for s in out["schemas"]:
            s.pop("id")
            for f in s["fields"]:
                f.pop("id")
        for c in out["collections"]:
            c.pop("id")
        return out

    wanted = _design()
    _field(wanted, "depth")["label"] = "Depth"
    found = d.compare(strip(_design()), wanted)
    assert [c.key for c in found] == ["field:sample:depth:label"]


def test_a_parent_change_cant_be_applied() -> None:
    wanted = _design()
    wanted["schemas"].append({"id": "s0", "name": "site", "fields": []})
    wanted["schemas"][0]["parent"] = "site"
    found = _by_key(d.compare(_design(), wanted))
    assert not found["schema:s1:parent"].applicable


def test_advance_takes_only_what_was_applied() -> None:
    wanted = _design()
    wanted["schemas"][0]["fields"].append(
        {
            "id": "f9",
            "name": "note",
            "type": "string",
            "required": False,
            "restrictions": {},
        }
    )
    _field(wanted, "depth")["name"] = "depth_m"
    wanted["schemas"][0]["fields"] = [
        f for f in wanted["schemas"][0]["fields"] if f["name"] != "kind"
    ]
    keys = [c.key for c in d.compare(_design(), wanted) if c.safe]
    now = d.advance(_design(), wanted, keys)
    left = d.compare(now, wanted)
    assert [c.key for c in left] == ["field-:s1:f3"]
    assert d.compare(d.advance(now, wanted, ["field-:s1:f3"]), wanted) == []


def test_renames_carry_to_everything_that_names_them() -> None:
    """After the safe changes are made, comparing again finds nothing: no
    false uniqueness rule, no stuck move, no retargeted reference."""
    base = {
        "schemas": [
            {
                "id": "s1",
                "name": "site",
                "unique_keys": [["a", "b"]],
                "fields": [
                    {"id": "fa", "name": "a", "type": "string"},
                    {"id": "fb", "name": "b", "type": "string"},
                ],
            },
            {
                "id": "s2",
                "name": "plot",
                "parent": "site",
                "fields": [
                    {
                        "id": "fr",
                        "name": "near",
                        "type": "reference",
                        "restrictions": {"schema": "site"},
                    },
                ],
            },
        ],
        "collections": [],
    }
    wanted = copy.deepcopy(base)
    wanted["schemas"][0]["name"] = "location"
    wanted["schemas"][0]["fields"][0]["name"] = "aa"
    wanted["schemas"][0]["unique_keys"] = [["aa", "b"]]
    wanted["schemas"][1]["parent"] = "location"
    wanted["schemas"][1]["fields"][0]["restrictions"] = {"schema": "location"}
    first = d.compare(base, wanted)
    assert all(c.safe for c in first), [c.reason for c in first if not c.safe]
    now = d.advance(base, wanted, [c.key for c in first])
    assert d.compare(now, wanted) == []
