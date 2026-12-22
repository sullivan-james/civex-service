"""The release estimate: about what a release would hold, from a sample."""

from __future__ import annotations

import pytest

from civex.domain import permissions
from civex.domain.permissions import Permissions
from civex.domain.release import ReleaseScope
from civex.domain.release_rules import ReleaseRules
from civex.domain.query import RecordQuery


@pytest.fixture()
def study(ctx):
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "name", "string")
    ctx.schema_svc.add_field("site", "photo", "file")
    ctx.schema_svc.add_field("site", "sound", "file")
    ctx.collection_svc.create("north")
    ctx.collection_svc.create("south")
    for i in range(40):
        photo = ctx.file_svc.store_bytes(f"p{i}".encode() + b"x" * 8, f"p{i}.jpg")
        sound = ctx.file_svc.store_bytes(b"s" * 100 + str(i).encode(), f"s{i}.wav")
        ctx.record_svc.add(
            "north" if i % 4 else "south",
            "site",
            {"name": f"S{i}", "photo": photo.to_dict(), "sound": sound.to_dict()},
        )
    ctx.commit()
    return ctx


def test_whole_scope_read_is_exact_and_agrees_with_the_plan(study):
    rules = ReleaseRules(not_kinds=[".wav"])
    scope = ReleaseScope(rules=rules)
    est = study.release_svc.estimate(scope, sample=1000)
    plan = study.release_svc.plan(scope)
    assert est.estimated is False and est.sampled == 40 == est.records
    assert est.collections == {"north": 30, "south": 10}
    assert (est.files, est.file_bytes) == (plan.files, plan.file_bytes)
    assert (est.omitted_files, est.omitted_bytes) == (
        plan.omitted_files,
        plan.omitted_bytes,
    )
    assert est.kept_by_kind == plan.kept_by_kind
    assert est.omitted_by_kind == plan.omitted_by_kind
    assert est.omitted_by_reason == plan.omitted_by_reason
    assert est.kept_by_field["site.photo"]["files"] == 40
    assert est.omitted_by_field["site.sound"]["files"] == 40
    assert "site.sound" not in est.kept_by_field


def test_a_sample_is_scaled_to_the_scope(study):
    est = study.release_svc.estimate(ReleaseScope(), sample=10, seed=3)
    assert est.estimated is True and est.sampled == 10 and est.records == 40
    assert est.collections == {"north": 30, "south": 10}  # counted, not scaled
    assert est.files == 80  # 10 records x 2 files x 4
    assert est.kept_by_field["site.photo"]["files"] == 40


def test_a_field_left_out_counts_against_its_field_by_kind_dot_name(study):
    scope = ReleaseScope(
        rules=ReleaseRules(leave_out_fields=["site.sound"], only_kinds=[".jpg"])
    )
    est = study.release_svc.estimate(scope, sample=1000)
    assert est.omitted_by_field["site.sound"]["files"] == 40
    assert "site.sound" not in est.kept_by_field
    # Left out with its field: not listed in the release as an omitted file.
    assert est.omitted_files == 0


def test_collections_and_chosen_records(study):
    est = study.release_svc.estimate(ReleaseScope(collections=["south"]))
    assert est.records == 10 and est.collections == {"south": 10}
    ids = [
        r.id for r in study.record_svc.query_records(RecordQuery(collection="north"))
    ][:5]
    est = study.release_svc.estimate(ReleaseScope(records=[str(i) for i in ids]))
    assert est.records == 5 and est.files == 10


def test_a_query_is_counted_and_sampled(study):
    est = study.release_svc.estimate(
        ReleaseScope(query=RecordQuery(collection="north")), sample=6
    )
    assert est.records == 30 and est.sampled == 6 and est.estimated
    assert est.files == 60


def test_a_reader_of_some_collections_sees_only_those(study):
    south = next(d.id for d in study.collection_svc.list_all() if d.name == "south")
    limited = Permissions.of(permissions.READ, read_collections=[south])
    study.release_svc._permissions = limited  # noqa: SLF001 - test seam
    est = study.release_svc.estimate(ReleaseScope(), sample=1000)
    assert est.records == 10 and est.collections == {"south": 10}


def test_the_fit_is_checked_against_limits(study):
    est = study.release_svc.estimate(
        ReleaseScope(), max_bytes=500, max_file_bytes=None, check_fit=True
    )
    assert est.fit is not None and est.fit["fits"] is False
    assert est.fit["drop"][0]["accept"] == ".wav"


def test_the_route_answers_with_the_same_body_as_plan(releases_client, study):
    got = releases_client.post(
        "/api/releases/estimate",
        json={"rules": {"not_kinds": [".wav"]}, "target": "zenodo", "sample": 5},
    )
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["estimated"] is True and body["records"] == 40
    assert body["fit"]["fits"] is True
    assert set(body["omitted_by_field"]) == {"site.sound"}
