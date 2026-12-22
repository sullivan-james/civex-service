"""The deposit flow end to end: a real release, a fake Zenodo."""

from __future__ import annotations

import dataclasses
import io
import zipfile

import pytest

from civex.domain.exceptions import ValidationError
from civex.services.deposit_target import DepositError, DepositState
from civex.services.deposit_zenodo import ZenodoTarget

from .fake_zenodo import TOKEN, FakeZenodo


@pytest.fixture()
def study(ctx):
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "name", "string")
    ctx.schema_svc.add_field("site", "photo", "file")
    ctx.collection_svc.create("north")
    for i, data in enumerate((b"photo one", b"photo two", b"photo three")):
        f = ctx.file_svc.store_bytes(data, f"p{i}.jpg")
        ctx.record_svc.add("north", "site", {"name": f"S{i}", "photo": f.to_dict()})
    ctx.commit()
    return ctx


def _release(ctx, **kw):
    ctx.release_svc.update_project_citation(
        {
            "creators": kw.pop("creators", [{"given": "Ada", "family": "Lovelace"}]),
            "licence": kw.pop("licence", {"spdx_id": "CC-BY-4.0"}),
        }
    )
    ctx.release_svc.create("v1", "Lake cores", description="Cores.", **kw)
    ctx.commit()


@pytest.fixture()
def fake():
    with FakeZenodo() as f:
        yield f


def _target(fake, **limits):
    t = ZenodoTarget(TOKEN, fake.url, sleep=lambda s: None)
    if limits:
        t.limits = dataclasses.replace(t.limits, **limits)
    return t


def _zipped(fake):
    """A repository that takes so few files that the attached ones are zipped."""
    return _target(fake, max_files=11)


def _keys(fake):
    (rec,) = fake.records.values()
    return set(rec["files"])


def test_a_release_is_deposited_published_and_its_doi_written_back(study, fake):
    _release(study)
    states = []
    result = study.deposit_svc.deposit(
        "v1", _target(fake), on_state=lambda s: states.append(s.to_dict())
    )
    assert result.published and result.doi.startswith("10.5072/")
    keys = _keys(fake)
    # The release with every format ticked: a bag, its payload zipped, and
    # its small documentation files also as they are, to preview.
    assert keys == {
        "README.md",
        "fields.csv",
        "bagit.txt",
        "bag-info.txt",
        "manifest-sha256.txt",
        "tagmanifest-sha256.txt",
        "files.zip",
        "release.json",
        "CITATION.cff",
        "datapackage.json",
    }  # (no datacite.json: this citation names no publisher)
    rec = next(iter(fake.records.values()))
    with zipfile.ZipFile(io.BytesIO(rec["files"]["files.zip"]["data"])) as zf:
        for name in ("release.json", "CITATION.cff", "datapackage.json"):
            # Copies: the same bytes as in the bag.
            assert zf.read(f"data/{name}") == rec["files"][name]["data"]
        # The data and the tables go once.
        assert not any(k.endswith(".csv") and k != "fields.csv" for k in keys)
    rec = next(iter(fake.records.values()))
    assert rec["published"]
    readme = rec["files"]["README.md"]["data"].decode()
    assert (
        f"https://doi.org/{result.doi}" in readme
    )  # the reserved DOI is in the package
    with zipfile.ZipFile(io.BytesIO(rec["files"]["files.zip"]["data"])) as zf:
        assert result.doi in zf.read("data/CITATION.cff").decode()
    assert result.doi in rec["files"]["bag-info.txt"]["data"].decode()
    assert study.release_svc.get("v1").doi == result.doi
    assert states and states[-1]["published"]


def test_a_deposit_unzipped_where_it_was_downloaded_is_the_release_bag(
    study, fake, tmp_path
):
    """Each file goes once; download them all into one folder and unzip the
    zips there, and it is the release's bag, as its download gives it."""
    import bagit as bagit_lib

    _release(study)
    study.deposit_svc.part_bytes = 12  # zips in parts: the rule holds for each
    study.deposit_svc.loose = False
    t = _target(fake)
    study.deposit_svc.deposit("v1", t)
    (rec,) = fake.records.values()
    folder = tmp_path / "downloaded"
    folder.mkdir()
    for key, f in rec["files"].items():
        (folder / key).write_bytes(f["data"])
    # The previewed copies are the bag's own files again: unzipping puts
    # them back in data/ (here, the loose copies are left beside the bag).
    for z in [p for p in folder.iterdir() if p.suffix == ".zip"]:
        with zipfile.ZipFile(z) as zf:
            zf.extractall(folder)
        z.unlink()
    bag = bagit_lib.Bag(str(folder))
    bag.validate()
    data = folder / "data"
    assert (data / "bundle.civex.zip").is_file() and (
        data / "datapackage.json"
    ).is_file()
    assert len(list((data / "files").rglob("*.jpg"))) == 3
    # The same layout as the release's own download.
    names = {p.relative_to(folder).as_posix() for p in data.rglob("*") if p.is_file()}
    assert {"data/release.json", "data/CITATION.cff"} <= names


def test_without_a_bag_the_deposit_unzips_into_the_release_folder(
    study, fake, tmp_path
):
    _release(study, views=["civex", "datapackage", "datacite"])
    study.deposit_svc.loose = False
    study.deposit_svc.deposit("v1", _target(fake))
    (rec,) = fake.records.values()
    keys = set(rec["files"])
    # The release's own files go as they are (they preview); its folders
    # (tables/, files/) go in the zip.
    assert {
        "release.json",
        "CITATION.cff",
        "datapackage.json",
        "bundle.civex.zip",
    } <= keys
    assert not {"bagit.txt", "manifest-sha256.txt"} & keys
    with zipfile.ZipFile(io.BytesIO(rec["files"]["files.zip"]["data"])) as zf:
        names = set(zf.namelist())
    assert any(n.startswith("tables/") for n in names)
    assert any(n.startswith("files/") for n in names)
    # Every path datapackage.json names is there once unzipped beside it.
    import json as _json

    doc = _json.loads(rec["files"]["datapackage.json"]["data"])
    assert {r["path"] for r in doc["resources"]} <= names


def test_a_stopped_deposit_sends_only_what_is_left(study, fake):
    _release(study)
    last = {}
    fake.fail += [("PUT", "files.zip", 400)]
    with pytest.raises(DepositError):
        study.deposit_svc.deposit(
            "v1", _zipped(fake), on_state=lambda s: last.update(s.to_dict())
        )
    assert last["sent"] and "files.zip" not in last["sent"]
    before = fake.calls("PUT", "/content")
    state = DepositState.from_dict(last)
    result = study.deposit_svc.deposit("v1", _zipped(fake), state)
    assert result.published
    # Only the zip (and nothing already recorded) was sent on the retry.
    assert fake.calls("PUT", "/content") - before == 1
    assert len(fake.records) == 1


def test_a_draft_that_is_gone_starts_again(study, fake):
    _release(study)
    state = None
    first = study.deposit_svc.deposit("v1", _target(fake), publish=False)
    state = first.state
    assert not first.published and state.draft_id
    study.deposit_svc.discard(_target(fake), state)
    again = study.deposit_svc.deposit("v1", _target(fake), state, publish=False)
    assert again.state.draft_id != state.draft_id or again.state.sent
    assert len(again.state.sent) >= 7


def test_a_draft_is_published_later_and_never_twice(study, fake):
    _release(study)
    t = _target(fake)
    first = study.deposit_svc.deposit("v1", t, publish=False)
    assert study.release_svc.get("v1").doi is None  # not a citation until it is live
    done = study.deposit_svc.publish_draft("v1", t, first.state)
    assert done.published and study.release_svc.get("v1").doi == done.doi
    n = fake.calls("POST", "/actions/publish")
    again = study.deposit_svc.deposit("v1", t, done.state)
    assert again.published and fake.calls("POST", "/actions/publish") == n
    with pytest.raises(ValidationError):
        study.deposit_svc.discard(t, done.state)


def test_a_release_without_authors_or_licence_is_refused_before_anything_is_made(
    study, fake
):
    _release(study, creators=[], licence=None)
    plan = study.deposit_svc.plan("v1", _target(fake))
    assert not plan.ready and len(plan.problems) == 2
    with pytest.raises(ValidationError):
        study.deposit_svc.deposit("v1", _target(fake))
    assert not fake.records


def test_a_package_the_repository_cannot_take_is_refused(study, fake):
    _release(study)
    t = _target(fake)
    t.limits = type(t.limits)(max_files=3)
    plan = study.deposit_svc.plan("v1", t)
    assert any("takes 3" in p for p in plan.problems)


def test_the_files_split_into_several_zips_when_they_are_large(study, fake):
    _release(study)
    study.deposit_svc.part_bytes = 12
    study.deposit_svc.loose = False
    study.deposit_svc.deposit("v1", _target(fake))
    keys = _keys(fake)
    assert "files.zip" not in keys and {"files-001.zip", "files-002.zip"} <= keys


def test_a_token_that_is_wrong_stops_before_a_draft_is_made(study, fake):
    _release(study)
    with pytest.raises(DepositError):
        study.deposit_svc.deposit(
            "v1", ZenodoTarget("nope", fake.url, sleep=lambda s: None)
        )
    assert not fake.records


def test_state_round_trips_as_plain_data(study, fake):
    _release(study)
    state = study.deposit_svc.deposit("v1", _target(fake), publish=False).state
    import json

    again = DepositState.from_dict(json.loads(json.dumps(state.to_dict())))
    assert again == state
    assert TOKEN not in json.dumps(state.to_dict())


def _split(study, fake, **kw):
    _release(study)
    study.deposit_svc.part_bytes = 12  # one photo per zip part
    study.deposit_svc.loose = False
    t = _target(fake, max_files=9, max_bytes=10**9, record_files=9, record_bytes=10**9)
    return t, study.deposit_svc.deposit("v1", t, **kw)


def test_a_release_too_big_for_one_record_is_split_across_several(study, fake):
    t, result = _split(study, fake)
    state = result.state
    assert state.records == len(fake.records) >= 2
    first, *rest = [fake.records[h.draft_id] for h in state.holders()]
    assert "README.md" in first["files"] and "bagit.txt" in first["files"]
    assert all(
        set(r["files"]) <= {f"files-{i:03d}.zip" for i in range(1, 9)} for r in rest
    )
    every = set().union(*(set(r["files"]) for r in fake.records.values()))
    assert {"files-001.zip", "files-002.zip", "files-003.zip"} <= every
    n = state.records
    titles = [
        fake.records[h.draft_id]["public"]["metadata"]["title"] for h in state.holders()
    ]
    assert titles == [f"Lake cores (part {i} of {n})" for i in range(1, n + 1)]
    rel = [
        {
            (r["relation_type"]["id"], r["identifier"])
            for r in fake.records[h.draft_id]["public"]["metadata"].get(
                "related_identifiers", []
            )
        }
        for h in state.holders()
    ]
    dois = state.dois
    assert rel[0] == {("haspart", d) for d in dois[1:]}
    assert ("ispartof", dois[0]) in rel[1] and ("continues", dois[0]) in rel[1]
    if n > 2:
        assert ("continues", dois[1]) in rel[2]
    assert all(h.published for h in state.holders())
    assert result.doi == dois[0] and study.release_svc.get("v1").doi == dois[0]


def test_a_split_plan_lists_each_record(study, fake):
    _release(study)
    study.deposit_svc.part_bytes = 12
    study.deposit_svc.loose = False
    t = _target(fake, max_files=9, max_bytes=10**9, record_files=9, record_bytes=10**9)
    plan = study.deposit_svc.plan("v1", t)
    assert plan.ready and len(plan.records) >= 2
    assert "README.md" in plan.records[0]
    assert not fake.records


def test_a_stopped_split_deposit_carries_on_record_by_record(study, fake):
    _release(study)
    study.deposit_svc.part_bytes = 12
    study.deposit_svc.loose = False
    t = _target(fake, max_files=9, max_bytes=10**9, record_files=9, record_bytes=10**9)
    kept = {}
    fake.fail.append(("PUT", "files-003.zip/content", 400))
    with pytest.raises(DepositError):
        study.deposit_svc.deposit(
            "v1",
            t,
            on_state=lambda s: kept.update(s=DepositState.from_dict(s.to_dict())),
        )
    state = kept["s"]
    made, had = len(fake.records), len(state.sent)
    before = fake.calls("PUT", "/content")
    result = study.deposit_svc.deposit("v1", t, state)
    assert result.published and len(fake.records) == made  # no record made twice
    sent_again = fake.calls("PUT", "/content") - before
    assert sent_again == len(result.state.sent) - had == 1


def test_a_resume_with_files_grouped_differently_is_refused(study, fake):
    _release(study)
    study.deposit_svc.part_bytes = 12
    study.deposit_svc.loose = False
    t = _target(fake, max_files=9, max_bytes=10**9, record_files=9, record_bytes=10**9)
    state = study.deposit_svc.deposit("v1", t, publish=False).state
    study.deposit_svc.part_bytes = 10**6
    with pytest.raises(ValidationError, match="grouped differently"):
        study.deposit_svc.deposit("v1", t, state)


def test_a_split_draft_is_published_and_discarded_whole(study, fake):
    t, result = _split(study, fake, publish=False)
    state = result.state
    study.deposit_svc.discard(t, state)
    assert not fake.records
    t, result = _split_again(study, fake)
    done = study.deposit_svc.publish_draft("v1", t, result.state)
    assert done.published and all(h.published for h in done.state.holders())


def _split_again(study, fake):
    study.deposit_svc.part_bytes = 12
    study.deposit_svc.loose = False
    t = _target(fake, max_files=9, max_bytes=10**9, record_files=9, record_bytes=10**9)
    return t, study.deposit_svc.deposit("v1", t, publish=False)


def test_a_published_deposit_takes_the_corrected_details_and_keeps_its_doi(study, fake):
    _release(study)
    t = _target(fake)
    result = study.deposit_svc.deposit("v1", t, access="restricted")
    (rid,) = fake.records
    files = dict(fake.records[rid]["files"])
    study.release_svc.correct(
        "v1", title="Lake cores, corrected", citation={"keywords": ["mud"]}
    )
    study.commit()
    study.deposit_svc.update_published("v1", t, result.state)
    rec = fake.records[rid]
    meta = rec["public"]["metadata"]
    assert meta["title"] == "Lake cores, corrected"
    assert meta["subjects"] == [{"subject": "mud"}]
    assert rec["doi"] == result.doi and rec["edits"] == 1
    assert rec["files"] == files
    assert rec["public"]["access"]["files"] == "restricted"  # kept as it was


def test_an_update_keeps_what_was_set_at_zenodo_that_civex_sends_nothing_for(
    study, fake
):
    _release(study)
    t = _target(fake)
    result = study.deposit_svc.deposit("v1", t)
    (rid,) = fake.records
    at_zenodo = {
        "funding": [{"funder": {"name": "Set at Zenodo"}}],
        "contributors": [{"person_or_org": {"name": "Z"}, "role": {"id": "other"}}],
        "related_identifiers": [{"identifier": "10.1/z", "scheme": "doi"}],
        "additional_descriptions": [
            {"description": "How it was made", "type": {"id": "methods"}}
        ],
    }
    for state in ("draft", "public"):
        fake.records[rid][state]["metadata"] |= at_zenodo
    study.release_svc.correct("v1", title="Lake cores, again")
    study.commit()
    study.deposit_svc.update_published("v1", t, result.state)
    meta = fake.records[rid]["public"]["metadata"]
    assert meta["title"] == "Lake cores, again"
    for key in ("funding", "contributors", "related_identifiers"):
        assert meta[key] == at_zenodo[key]
    kinds = [d["type"]["id"] for d in meta["additional_descriptions"]]
    assert kinds[0] == "methods" and kinds.count("methods") == 1


def test_a_split_deposit_update_keeps_part_titles_and_relations(study, fake):
    t, result = _split(study, fake)
    study.release_svc.correct("v1", title="Lake cores II")
    study.commit()
    # A related work set at Zenodo on part 1 stays beside the part relations.
    first = result.state.holders()[0].draft_id
    own = {"identifier": "10.1234/zenodo-side", "scheme": "doi"}
    m = fake.records[first]["public"]["metadata"]  # (the draft too, once published)
    m["related_identifiers"] = [*m["related_identifiers"], own]
    study.deposit_svc.update_published("v1", t, result.state)
    n = result.state.records
    for i, h in enumerate(result.state.holders(), start=1):
        meta = fake.records[h.draft_id]["public"]["metadata"]
        assert meta["title"] == f"Lake cores II (part {i} of {n})"
        assert meta["related_identifiers"]
    related = fake.records[first]["public"]["metadata"]["related_identifiers"]
    assert own in related and len(related) == n  # n - 1 part relations + own


def test_what_is_taken_off_the_citation_goes_from_zenodo_too(study, fake):
    _release(study)
    study.release_svc.correct(
        "v1",
        citation={
            "contributors": [{"family": "Li", "given": "Bo", "role": "Editor"}],
            "funding": [
                {"funder_name": "G Fund", "award_number": "7", "award_title": "G"}
            ],
            "keywords": ["mud"],
        },
    )
    study.commit()
    t = _target(fake)
    result = study.deposit_svc.deposit("v1", t)
    (rid,) = fake.records
    m = fake.records[rid]["public"]["metadata"]  # (the draft too, once published)
    m["subjects"] = [*m["subjects"], {"subject": "own"}]
    study.release_svc.correct(
        "v1", citation={"contributors": [], "funding": [], "keywords": []}
    )
    study.commit()
    study.deposit_svc.update_published("v1", t, result.state)
    meta = fake.records[rid]["public"]["metadata"]
    assert "contributors" not in meta and "funding" not in meta
    assert meta["subjects"] == [{"subject": "own"}]


def test_an_update_is_refused_as_a_deposit_would_be(study, fake):
    _release(study)
    t = _target(fake)
    result = study.deposit_svc.deposit("v1", t)
    (rid,) = fake.records
    edits = fake.records[rid].get("edits", 0)
    study.release_svc.correct(
        "v1", citation={"funding": [{"funder_name": "G Fund", "award_number": "7"}]}
    )
    study.commit()
    with pytest.raises(ValidationError, match="title of grant 7"):
        study.deposit_svc.update_published("v1", t, result.state)
    assert fake.records[rid].get("edits", 0) == edits


def test_an_unpublished_deposit_cannot_be_updated(study, fake):
    _release(study)
    t = _target(fake)
    state = study.deposit_svc.deposit("v1", t, publish=False).state
    with pytest.raises(ValidationError):
        study.deposit_svc.update_published("v1", t, state)


def test_an_old_state_without_parts_still_reads():
    old = {
        "target": "zenodo",
        "base_url": "x",
        "draft_id": "1",
        "sent": {},
        "gone_field": 1,
    }
    state = DepositState.from_dict(old)
    assert state.records == 1 and state.parts == [] and state.part_of("README.md") == 1


def _zips(study, tmp_path):
    _release(study)
    study.deposit_svc.part_bytes = 12  # one photo per zip part
    study.deposit_svc.loose = False
    study.deposit_svc._scratch = lambda: tmp_path  # noqa: SLF001 - test seam


def test_zip_parts_store_the_files_as_they_are_and_read_back(study, fake, tmp_path):
    import io
    import zipfile

    _zips(study, tmp_path)
    study.deposit_svc.deposit("v1", _target(fake))
    (rec,) = fake.records.values()
    with zipfile.ZipFile(io.BytesIO(rec["files"]["files-001.zip"]["data"])) as zf:
        assert zf.testzip() is None
        assert {i.compress_type for i in zf.infolist()} == {zipfile.ZIP_STORED}
        assert any(zf.read(n) == b"photo one" for n in zf.namelist())


def test_the_next_part_is_built_while_one_is_sent(study, fake, tmp_path):
    import time

    _zips(study, tmp_path)
    t = _target(fake)
    seen = []
    upload = t.upload

    def watching(draft, file, on_bytes=None):
        if file.key == "files-001.zip":
            end = time.time() + 5
            while time.time() < end and not list(tmp_path.glob("*/files-002.zip")):
                time.sleep(0.01)
            seen.append(bool(list(tmp_path.glob("*/files-002.zip"))))
        return upload(draft, file, on_bytes)

    t.upload = watching
    study.deposit_svc.deposit("v1", t)
    assert seen == [True]
    assert not list(tmp_path.glob("*/files-*.zip"))  # all removed once sent


def test_without_room_for_two_parts_they_are_built_in_turn(
    study, fake, tmp_path, monkeypatch
):
    import shutil as real

    from civex.services import deposit_service

    _zips(study, tmp_path)
    # Only the photos in the zips (no bag, no tables beside them).
    study.release_svc.correct("v1", views=["civex", "datacite"])
    study.commit()
    usage = real.disk_usage(tmp_path)
    one = deposit_service._SCRATCH_MARGIN + 15  # noqa: SLF001 - one part, not two
    monkeypatch.setattr(
        deposit_service.shutil, "disk_usage", lambda p: usage._replace(free=one)
    )
    building, listed = [], []
    study.deposit_svc.deposit(
        "v1",
        _target(fake),
        on_building=lambda k, d, t: building.append((k, d, t)),
        on_listing=listed.extend,
    )
    assert {"README.md", "files-001.zip"} <= {f.key for f in listed}
    assert {k for k, _, _ in building} >= {"files-001.zip", "files-002.zip"}
    assert all(d <= t for _, d, t in building)


def test_without_room_for_one_part_nothing_is_made(study, fake, tmp_path, monkeypatch):
    import shutil as real

    from civex.services import deposit_service

    _zips(study, tmp_path)
    usage = real.disk_usage(tmp_path)
    monkeypatch.setattr(
        deposit_service.shutil, "disk_usage", lambda p: usage._replace(free=10)
    )
    with pytest.raises(ValidationError, match="isn't room"):
        study.deposit_svc.deposit("v1", _target(fake))
    assert all(not r["files"] for r in fake.records.values())


def test_scratch_left_by_a_killed_deposit_is_cleared(study, fake, tmp_path):
    import os
    import time

    _zips(study, tmp_path)
    old = tmp_path / "civex-deposit-old"
    (old / "x").mkdir(parents=True)
    (old / "files-001.zip").write_bytes(b"x")
    fresh = tmp_path / "civex-deposit-fresh"
    fresh.mkdir()
    long_ago = time.time() - 13 * 3600
    os.utime(old, (long_ago, long_ago))
    study.deposit_svc.plan("v1", _target(fake))
    assert not old.exists() and fresh.exists()
