"""The Zenodo client against a local fake InvenioRDM server (never the real one)."""

import hashlib

import pytest

from civex.domain.citation import check_citation
from civex.domain import deposit as d
from civex.domain import release as rules
from civex.domain.exceptions import ValidationError
from civex.services.deposit_target import (
    CHECKSUM,
    GONE,
    TOKEN,
    UNAVAILABLE,
    DepositError,
    UploadFile,
)
from civex.services.deposit_zenodo import ZenodoTarget
from .fake_zenodo import TOKEN as GOOD, FakeZenodo


def _meta():
    return d.metadata_from(
        rules.CitationFacts(
            name="v1",
            citation=check_citation(
                {
                    "title": "T",
                    "creators": [{"given": "Ada", "family": "Lovelace"}],
                    "licence": {"spdx_id": "CC-BY-4.0"},
                }
            ),
            year="2026",
            date="2026-12-04",
            content_hash="sha256:x",
        )
    )


def _file(tmp_path, key="a.txt", data=b"hello world"):
    p = tmp_path / key
    p.write_bytes(data)
    return UploadFile(
        key,
        p,
        len(data),
        hashlib.md5(data).hexdigest(),
        hashlib.sha256(data).hexdigest(),
    )


@pytest.fixture
def fake():
    with FakeZenodo() as f:
        yield f


def _target(fake, token=GOOD, **kw):
    return ZenodoTarget(token, fake.url, sleep=lambda s: None, **kw)


def test_the_whole_flow(fake, tmp_path):
    z = _target(fake)
    z.account()
    draft = z.create(_meta())
    draft = z.reserve_doi(draft)
    assert draft.doi == f"10.5072/zenodo.{draft.id}"
    seen = []
    assert (
        z.upload(draft, _file(tmp_path), seen.append)
        == "md5:" + hashlib.md5(b"hello world").hexdigest()
    )
    assert sum(seen) == 11
    z.set_metadata(draft, _meta())
    assert z.state(draft) == "draft"
    done = z.publish(draft)
    assert done.doi == draft.doi  # the reserved DOI survived the metadata update
    assert z.state(draft) == "published"


def test_a_file_already_there_is_not_sent_again(fake, tmp_path):
    z = _target(fake)
    draft = z.create(_meta())
    f = _file(tmp_path)
    z.upload(draft, f)
    z.upload(draft, f)
    assert fake.calls("PUT", "/content") == 1


def test_a_half_sent_file_is_sent_again_without_a_second_start(fake, tmp_path):
    z = _target(fake)
    draft = z.create(_meta())
    fake.fail.append(("POST", "/commit", 400))
    with pytest.raises(DepositError):
        z.upload(draft, _file(tmp_path))
    z.upload(draft, _file(tmp_path))
    starts = [p for m, p in fake.log if m == "POST" and p.endswith("/draft/files")]
    assert len(starts) == 1


def test_busy_answers_are_waited_out_then_given_up(fake, tmp_path):
    waits = []
    z = ZenodoTarget(GOOD, fake.url, sleep=waits.append, attempts=3)
    fake.fail += [("GET", "/api/user/records", 429), ("GET", "/api/user/records", 503)]
    z.account()
    assert len(waits) == 2
    fake.fail += [("GET", "/api/user/records", 503)] * 3
    with pytest.raises(DepositError) as e:
        z.account()
    assert e.value.code == UNAVAILABLE


def test_a_dropped_put_repeats_but_a_create_does_not(fake, tmp_path):
    z = _target(fake)
    fake.fail.append(("POST", "/api/records", 502))
    with pytest.raises(DepositError):
        z.create(_meta())
    assert fake.calls("POST", "/api/records") == 1
    draft = z.create(_meta())
    fake.fail.append(("PUT", "/content", 502))
    seen = []
    z.upload(draft, _file(tmp_path), seen.append)
    assert sum(seen) == 11  # the thrown-away attempt was taken back


def test_a_bad_token_and_a_token_without_permission(fake):
    with pytest.raises(DepositError) as e:
        _target(fake, "wrong").account()
    assert e.value.code == TOKEN and "wrong" not in str(e.value)
    fake.scopes_ok = False
    with pytest.raises(DepositError) as e:
        _target(fake).create(_meta())
    assert e.value.code == TOKEN and "deposit:actions" in str(e.value)


def test_a_file_that_arrives_different_is_caught(fake, tmp_path):
    z = _target(fake)
    draft = z.create(_meta())
    fake.corrupt = True
    with pytest.raises(DepositError) as e:
        z.upload(draft, _file(tmp_path))
    assert e.value.code == CHECKSUM


def test_publishing_says_why_it_was_refused(fake):
    z = _target(fake)
    meta = _meta()
    meta.creators = []
    draft = z.create(meta)
    with pytest.raises(DepositError) as e:
        z.publish(draft)
    assert "metadata.creators" in str(e.value)


def test_discard_and_a_draft_that_is_gone(fake):
    z = _target(fake)
    draft = z.create(_meta())
    z.discard(draft)
    z.discard(draft)  # already gone is fine
    assert z.state(draft) == "gone"
    with pytest.raises(DepositError) as e:
        z.reserve_doi(draft)
    assert e.value.code == GONE


def test_a_second_reservation_returns_the_first_doi(fake):
    z = _target(fake)
    draft = z.create(_meta())
    first = z.reserve_doi(draft)
    assert z.reserve_doi(draft).doi == first.doi


def test_addresses_and_secrets():
    with pytest.raises(ValidationError):
        ZenodoTarget(GOOD, "http://zenodo.org")
    with pytest.raises(ValidationError):
        ZenodoTarget("  ", "https://sandbox.zenodo.org")
    assert GOOD not in repr(ZenodoTarget(GOOD, "https://sandbox.zenodo.org"))


def test_the_fake_answers_the_legacy_shape_to_plain_json():
    # What Zenodo does for `Accept: application/json`: no `pids`. The client
    # must ask for the InvenioRDM type, or a reserved DOI is never seen.
    import json
    import urllib.request

    with FakeZenodo() as z:

        def ask(accept):
            req = urllib.request.Request(
                z.url + "/api/records",
                data=b"{}",
                method="POST",
                headers={
                    "Authorization": f"Bearer {GOOD}",
                    "Accept": accept,
                    "Content-Type": "application/json",
                },
            )
            return json.load(urllib.request.urlopen(req))

        assert "pids" not in ask("application/json")
        assert ask("application/vnd.inveniordm.v1+json").get("doi") is None


def test_a_published_record_asks_a_community_to_include_it(fake, tmp_path):
    z = _target(fake)
    draft = z.reserve_doi(z.create(_meta()))
    z.upload(draft, _file(tmp_path), lambda n: None)
    z.set_metadata(draft, _meta())
    z.publish(draft)
    assert z.ask_community(draft.id, "birds") == "submitted"
    assert fake.records[draft.id]["asked"] == ["birds"]
    with pytest.raises(DepositError) as e:
        z.ask_community(draft.id, "no-such-community")
    assert e.value.code == "refused" or "did not take" in str(e.value)
    with pytest.raises(ValidationError):
        z.ask_community(draft.id, "https://zenodo.org/communities/birds")


def test_a_published_record_is_edited_keeping_its_doi_access_and_own_fields(
    fake, tmp_path
):
    t = _target(fake)
    draft = t.reserve_doi(t.create(_meta()))
    t.upload(draft, _file(tmp_path))
    t.set_metadata(draft, _meta())
    done = t.publish(draft)
    rid = draft.id
    fake.records[rid]["draft"]["metadata"]["references"] = [{"reference": "kept"}]
    fake.records[rid]["draft"]["access"]["files"] = "restricted"
    edit = t.edit(rid)
    assert edit.doi == done.doi
    meta = _meta()
    meta.title = "A new title"
    t.set_metadata(edit, meta)
    again = t.publish(edit)
    rec = fake.records[rid]
    assert again.doi == done.doi and rec["doi"] == done.doi
    assert rec["public"]["metadata"]["title"] == "A new title"
    assert rec["public"]["metadata"]["references"] == [{"reference": "kept"}]
    assert rec["public"]["access"]["files"] == "restricted"
    assert set(rec["files"]) == {"a.txt"}


def test_a_refusal_says_the_http_status_it_came_from() -> None:
    from civex.services.deposit_zenodo import ZenodoTarget

    refused = ZenodoTarget._refused  # noqa: SLF001 -- the one place the words are made
    for status, shown in (
        (401, "HTTP 401"),
        (403, "HTTP 403"),
        (404, "HTTP 404"),
        (502, "HTTP 502"),
        (400, "HTTP 400"),
    ):
        assert shown in str(refused(None, status, b"{}"))  # type: ignore[arg-type]
    assert "HTTP 502: Bad gateway" in str(
        refused(None, 502, b'{"message": "Bad gateway"}')
    )  # type: ignore[arg-type]
