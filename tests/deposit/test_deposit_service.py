"""The deposit flow end to end: a real release, a fake Zenodo."""

from __future__ import annotations

import dataclasses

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
    ctx.dataset_svc.create("north")
    for i, data in enumerate((b"photo one", b"photo two", b"photo three")):
        f = ctx.file_svc.store_bytes(data, f"p{i}.jpg")
        ctx.record_svc.add("north", "site", {"name": f"S{i}", "photo": f.to_dict()})
    ctx.commit()
    return ctx


def _release(ctx, **kw):
    ctx.release_svc.create(
        "v1",
        "Lake cores",
        authors=kw.pop("authors", [{"name": "Ada Lovelace"}]),
        licence=kw.pop("licence", "CC BY 4.0"),
        description="Cores.",
        **kw,
    )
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
    return _target(fake, max_files=9)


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
    assert {
        "README.md",
        "fields.csv",
        "files-index.csv",
        "civex-release.zip",
        "manifest-sha256.txt",
        "release.json",
        "CITATION.cff",
    } <= keys
    assert any(k.startswith("data-") for k in keys)
    rec = next(iter(fake.records.values()))
    assert rec["published"]
    readme = rec["files"]["README.md"]["data"].decode()
    assert (
        f"https://doi.org/{result.doi}" in readme
    )  # the reserved DOI is in the package
    assert result.doi in rec["files"]["CITATION.cff"]["data"].decode()
    assert study.release_svc.get("v1").doi == result.doi
    # The package fits the repository's limit on files, so the files go as they are.
    assert "files.zip" not in keys
    assert len([k for k in keys if k.endswith(".jpg")]) == 3
    assert states and states[-1]["published"]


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
    _release(study, authors=[], licence=None)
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
