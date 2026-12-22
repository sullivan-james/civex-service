"""The contract every adapter is held to: a round trip through the standard
changes only what the registry lists as lost, and the output passes the
standard's own validator.

It runs once per adapter in `ADAPTERS`; until the first adapter lands, the
fakes below prove the harness catches what it should.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from civex.domain import crosswalk
from civex.domain.crosswalk import ADAPTERS, Adapter, Files, Part
from civex.domain.crosswalk.contract import design_differences, round_trip_problems
from civex.domain.field_descriptors import FIELD_TYPES, restriction_keys

# A value for every restriction key; the shape is all the contract compares.
_RESTRICTION_SAMPLES: dict[str, Any] = {
    "choices": ["a", "b"],
    "max_length": 40,
    "from_filename": {"pattern": "{x}"},
    "min": 0,
    "max": 10,
    "unit": "m",
    "unit_code": "umol/kg",
    "precision": "month",
    "timezone": "Europe/London",
    "geometry_types": ["Point"],
    "bbox": [-10, 40, 10, 60],
    "accept": [".csv"],
    "max_size": 1000,
    "filename_template": "{name}",
    "upload_to_host": True,
    "schema": "site",
    "expression": "1 + 1",
    "result": "float",
    "decimals": 2,
}


def sample_design() -> dict[str, Any]:
    """One schema with a field of every type, each with every rule it takes."""
    fields = [
        {
            "id": f"00000000-0000-0000-0000-{i:012d}",
            "name": f"f_{dtype}",
            "label": f"F {dtype}",
            "type": dtype,
            "required": i % 2 == 0,
            "restrictions": {k: _RESTRICTION_SAMPLES[k] for k in sorted(keys)},
            "default_value": None,
        }
        for i, (dtype, keys) in enumerate(restriction_keys().items())
    ]
    site = {
        "id": "10000000-0000-0000-0000-000000000000",
        "name": "site",
        "label": "Site",
        "fields": [],
    }
    sample = {
        "id": "10000000-0000-0000-0000-000000000001",
        "name": "sample",
        "label": "Sample",
        "description": "Every type",
        "parent": "site",
        "display_template": "{f_string}",
        "unique_keys": [],
        "charts": [{"kind": "bar"}],
        "fields": fields,
    }
    collection = {
        "id": "20000000-0000-0000-0000-000000000000",
        "name": "c",
        "scope": "local",
        "timezone": None,
    }
    return {"schemas": [site, sample], "collections": [collection]}


def test_the_sample_covers_every_type_and_rule() -> None:
    assert set(_RESTRICTION_SAMPLES) == set().union(*restriction_keys().values())
    types = {f["type"] for s in sample_design()["schemas"] for f in s["fields"]}
    assert types == set(FIELD_TYPES)


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda a: a.standard)
def test_adapter_contract(adapter: Adapter) -> None:
    assert isinstance(adapter, Adapter)
    assert adapter.standard in crosswalk.registry().standards
    assert round_trip_problems(adapter, crosswalk.registry(), sample_design()) == []


# ---------------------------------------------------------------- the harness, on fakes


class _Fake:
    standard = "frictionless"
    name = "Fake Data Package"
    version = "2.0"
    exports: frozenset[Part] = frozenset({"design"})
    imports: frozenset[Part] = frozenset({"design"})

    def __init__(self, drop: str = "", invalid: bool = False) -> None:
        self.drop, self.invalid = drop, invalid

    def export(self, part: Part, document: Any) -> Files:
        return {"datapackage.json": json.dumps(document).encode()}

    def import_(self, part: Part, files: Files) -> Any:
        doc = json.loads(files["datapackage.json"])
        for s in doc["schemas"]:
            if self.drop == "charts":
                s["charts"] = []
            for f in s["fields"]:
                if self.drop == "unit":
                    f["restrictions"].pop("unit", None)
                if self.drop == "ids":
                    f.pop("id", None)
                if self.drop == "retype" and f["type"] == "date":
                    f.update(type="string", restrictions={}, label=None)
            if self.drop == "date":
                s["fields"] = [f for f in s["fields"] if f["type"] != "date"]
        return doc

    def validate(self, files: Files) -> list[str]:
        return ["not a Data Package"] if self.invalid else []


def test_the_fake_is_an_adapter() -> None:
    assert isinstance(_Fake(), Adapter)


def test_an_honest_round_trip_passes() -> None:
    assert round_trip_problems(_Fake(), crosswalk.registry(), sample_design()) == []


def test_losing_what_the_registry_says_is_lost_passes() -> None:
    # Frictionless can't hold charts (`schema.charts` is `none`).
    assert (
        round_trip_problems(_Fake(drop="charts"), crosswalk.registry(), sample_design())
        == []
    )


def test_losing_what_the_registry_says_is_kept_fails() -> None:
    found = round_trip_problems(
        _Fake(drop="unit"), crosswalk.registry(), sample_design()
    )
    assert (
        "frictionless: round trip lost field.float.restriction.unit, which the registry does not grade none"
        in found
    )
    assert any("field.formula.restriction.unit" in p for p in found)


def test_a_lossy_concept_may_change_but_not_vanish() -> None:
    # A date field is `lossy` in Frictionless: it may come back changed, never gone.
    found = round_trip_problems(
        _Fake(drop="date"), crosswalk.registry(), sample_design()
    )
    assert found == [
        "frictionless: round trip lost field.date, which the registry does not grade none"
    ]


def test_a_type_change_still_counts_what_the_field_lost() -> None:
    found = round_trip_problems(
        _Fake(drop="retype"), crosswalk.registry(), sample_design()
    )
    assert not any(
        "field.date:" in p or p.endswith("changed field.date") for p in found
    )
    for concept in (
        "field.label",
        "field.date.restriction.precision",
        "field.date.restriction.from_filename",
    ):
        assert any(f" {concept}," in p for p in found), (concept, found)


def test_losing_ids_is_seen() -> None:
    found = round_trip_problems(
        _Fake(drop="ids"), crosswalk.registry(), sample_design()
    )
    assert any("field.id" in p for p in found)


def test_invalid_output_fails() -> None:
    found = round_trip_problems(
        _Fake(invalid=True), crosswalk.registry(), sample_design()
    )
    assert found == ["frictionless: invalid output: not a Data Package"]


def test_differences_are_named_as_concepts() -> None:
    before = sample_design()
    after = copy.deepcopy(before)
    sample = after["schemas"][1]
    sample["label"] = "Changed"
    sample["fields"][0]["label"] = "Changed"
    after["collections"][0]["scope"] = "global"
    del sample["fields"][1]
    removed_type = before["schemas"][1]["fields"][1]["type"]
    assert design_differences(before, after) == {
        "schema.label": "changed",
        "field.label": "changed",
        "collection.scope": "changed",
        f"field.{removed_type}": "missing",
    }
