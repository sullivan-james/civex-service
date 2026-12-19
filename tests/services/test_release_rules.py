"""Release rules: what of the chosen records is published."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from civex.domain import deposit as deposit_rules
from civex.domain.exceptions import ValidationError
from civex.domain.release import ReleaseScope
from civex.domain.release_rules import ReleaseRules, fit_advice


@pytest.fixture()
def study(ctx):
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "name", "string")
    ctx.schema_svc.add_field("site", "contact", "string")
    ctx.schema_svc.add_field("site", "photo", "file")
    ctx.schema_svc.add_field("site", "sound", "file")
    ctx.collection_svc.create("north")
    for i in range(3):
        photo = ctx.file_svc.store_bytes(f"p{i}".encode() + b"x" * 8, f"p{i}.jpg")
        sound = ctx.file_svc.store_bytes(b"s" * (100 + i), f"s{i}.wav")
        ctx.record_svc.add(
            "north",
            "site",
            {
                "name": f"S{i}",
                "contact": f"person{i}@example.org",
                "photo": photo.to_dict(),
                "sound": sound.to_dict(),
            },
        )
    ctx.commit()
    return ctx


def _members(ctx, name):
    with ctx.release_svc.open_bundle(name) as (_, f):
        z = zipfile.ZipFile(io.BytesIO(f.read()))
    return z


def _make(ctx, name, **rules):
    scope = ReleaseScope(rules=ReleaseRules(**rules))
    return ctx.release_svc.create(name, name, scope=scope)


def test_rules_decide_each_file_by_kind_size_and_field():
    r = ReleaseRules(not_kinds=["audio/*"], max_file_bytes=50)
    assert r.file_reason("site", "photo", "a.wav", 1) == "kind"
    assert r.file_reason("site", "photo", "a.jpg", 51) == "too large"
    assert r.file_reason("site", "photo", "a.jpg", 5) is None
    only = ReleaseRules(only_kinds=[".jpg"], only_file_fields=["site.photo"])
    assert only.file_reason("site", "sound", "a.jpg", 1) == "field"
    assert only.file_reason("site", "photo", "a.wav", 1) == "kind"
    assert only.file_reason("other", "photo", "a.jpg", 1) == "field"


def test_a_record_keeps_a_note_of_a_file_left_out():
    sha = "a" * 64
    data = {
        "one": {"sha256": sha, "filename": "x.wav", "size": 5},
        "many": [
            {"sha256": "b" * 64, "filename": "y.jpg", "size": 1},
            {"sha256": "c" * 64, "filename": "z.wav", "size": 2},
        ],
        "secret": "hidden",
        "name": "n",
    }
    out, notes = ReleaseRules(not_kinds=[".wav"], leave_out_fields=["secret"]).apply(
        data, "site", "rec-1"
    )
    assert out["one"] is None and "secret" not in out and out["name"] == "n"
    assert [f["filename"] for f in out["many"]] == ["y.jpg"]
    assert {(n.field, n.sha256, n.size) for n in notes} == {
        ("one", sha, 5),
        ("many", "c" * 64, 2),
    }


def test_rules_are_validated_and_saved_in_the_scope():
    with pytest.raises(ValidationError):
        ReleaseRules(not_kinds=["nonsense/*"])
    with pytest.raises(ValidationError):
        ReleaseRules(max_file_bytes=-1)
    scope = ReleaseScope(
        collections=["north"],
        rules=ReleaseRules(
            not_kinds=["video/*"], max_file_bytes=9, leave_out_fields=["a"]
        ),
    )
    again = ReleaseScope.from_dict(json.loads(json.dumps(scope.to_dict())))
    assert again.rules == scope.rules and again.collections == ["north"]
    assert ReleaseScope(rules=ReleaseRules()).to_dict() == {}  # empty rules: none


def test_a_release_leaves_files_out_with_a_note_and_still_verifies(study):
    release = _make(study, "v1", not_kinds=["audio/*"])
    assert release.counts["files"] == 3 and release.counts["omitted"]["files"] == 3
    assert release.scope["rules"]["not_kinds"] == ["audio/*"]
    z = _members(study, "v1")
    lines = [json.loads(x) for x in z.read("omitted-files.jsonl").splitlines()]
    assert len(lines) == 3 and {n["reason"] for n in lines} == {"kind"}
    assert all(len(n["sha256"]) == 64 and n["filename"].endswith(".wav") for n in lines)
    records = [json.loads(x) for x in z.read("records.jsonl").splitlines()]
    assert all(r["data"]["sound"] is None and r["data"]["photo"] for r in records)
    assert study.release_svc.verify("v1").matches


def test_fields_left_out_go_from_the_data_and_the_dictionary(study):
    _make(study, "v1", leave_out_fields=["contact"])
    z = _members(study, "v1")
    assert b"example.org" not in z.read("records.jsonl")
    structure = json.loads(z.read("structure.json"))
    names = {f["name"] for s in structure["schemas"] for f in s["fields"]}
    assert "contact" not in names and "name" in names
    assert "contact" not in deposit_rules.render_fields_csv(structure)
    assert study.release_svc.verify("v1").matches


def test_different_rules_give_different_hashes(study):
    a = study.release_svc.create("a", "A")
    b = _make(study, "b", max_file_bytes=105)
    c = _make(study, "c", max_file_bytes=102)
    assert len({a.content_hash, b.content_hash, c.content_hash}) == 3
    assert (
        study.release_svc.create("d", "D", scope=ReleaseScope()).content_hash
        == a.content_hash
    )


def test_the_plan_counts_what_stays_and_what_goes(study):
    plan = study.release_svc.plan(ReleaseScope(rules=ReleaseRules(only_kinds=[".jpg"])))
    assert (plan.files, plan.file_bytes) == (3, 30)
    assert plan.omitted_files == 3 and plan.omitted_by_kind[".wav"]["files"] == 3
    assert plan.omitted_by_reason == {"kind": 3}
    assert plan.kept_by_kind[".jpg"] == {"files": 3, "bytes": 30}
    assert plan.fit is None
    whole = study.release_svc.plan(ReleaseScope())
    assert whole.files == 6 and whole.omitted_files == 0


def test_the_plan_says_whether_it_fits_and_what_to_leave_out(study):
    plan = study.release_svc.plan(ReleaseScope(), max_bytes=200, check_fit=True)
    assert plan.fit["fits"] is False and plan.fit["over_bytes"] == 333 - 200
    assert plan.fit["drop"][0]["kind"] == ".wav" and plan.fit["enough"] is True
    ok = study.release_svc.plan(
        ReleaseScope(rules=ReleaseRules(not_kinds=[".wav"])),
        max_bytes=200,
        check_fit=True,
    )
    assert ok.fit["fits"] is True and ok.fit["drop"] == []


def test_fit_advice_takes_the_largest_kinds_first():
    kept = {".tif": {"files": 2, "bytes": 900}, ".jpg": {"files": 9, "bytes": 300}}
    advice = fit_advice(kept, 500, 1000, 400)
    assert advice["largest_file_too_big"] and not advice["fits"]
    assert [d["kind"] for d in advice["drop"]] == [".tif"] and advice["enough"]


def test_the_readme_lists_what_was_left_out(study):
    release = _make(study, "v1", not_kinds=[".wav"], leave_out_fields=["contact"])
    from civex.domain.release import CitationFacts  # noqa: F401

    facts = study.release_svc.facts(release)
    text = deposit_rules.render_readme(facts, release.counts, [], [], False)
    assert "3 .wav" in text and "their kind" in text
    assert "`contact`" in text and "omitted-files.jsonl" in text


def test_the_routes_take_rules_and_return_the_preview(releases_client, study):
    body = {"rules": {"not_kinds": [".wav"]}, "target": "zenodo"}
    got = releases_client.post("/api/releases/plan", json=body)
    assert got.status_code == 200, got.text
    assert got.json()["omitted_files"] == 3 and got.json()["fit"]["fits"] is True
    assert (
        releases_client.post(
            "/api/releases/plan", json={"rules": {"not_kinds": ["nope/*"]}}
        ).status_code
        == 422
    )
