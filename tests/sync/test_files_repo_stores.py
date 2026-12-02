""" "Files this repo stores": an authority that keeps only some kinds of file.
Devices learn the rule when they sync and keep the bytes of other kinds to
themselves (their records sync in full); the authority refuses an upload of
one, and says where such a file is rather than calling it missing."""

from __future__ import annotations

import pytest

from civex.config import load_config, save_config
from civex.domain.exceptions import ValidationError
from civex.domain.file_types import FileTypeRule, kind_of, normalise_rule, not_taken
from civex.domain.sync import protocol_header


# -- the rule -----------------------------------------------------------------


def test_a_rule_is_written_as_a_fields_accepted_types():
    assert normalise_rule(" Image/*, RAW ,.raw, application/pdf") == (
        "image/*,.raw,application/pdf"
    )
    assert normalise_rule("") == ""
    for bad in ("image/nonsense", "spreadsheet/*", ".a/b", "."):
        with pytest.raises(ValidationError):
            normalise_rule(bad)


def test_a_file_is_judged_by_its_name():
    rule = FileTypeRule("image/*,.csv")
    assert rule.takes("IMG_1.JPG") and rule.takes("scan.heic") and rule.takes("t.csv")
    assert not rule.takes("shot.raw") and not rule.takes("song.mp3")
    assert not rule.takes("README")  # no extension: its kind can't be told
    assert FileTypeRule("").takes("anything.raw")
    assert FileTypeRule("application/pdf").takes("paper.PDF")


def test_why_a_file_stays_is_said_plainly():
    assert kind_of("a/b/Shot.RAW") == ".raw" and kind_of("README") == ""
    assert not_taken([".raw"]) == "this repo doesn't take .raw files"
    assert not_taken([".raw", ".mp3"]) == "this repo doesn't take .mp3 or .raw files"
    assert not_taken([""]) == "this repo doesn't take files without an extension"
    assert "2 more kinds" in not_taken([".a", ".b", ".c", ".d", ".e"])


def test_the_setting_round_trips_through_the_config_file(ctx):
    config = load_config()
    config.sync.stores_files = "image/*,.csv"
    save_config(config)
    assert load_config().sync.stores_files == "image/*,.csv"
    config.sync.stores_files = ""
    save_config(config)
    assert load_config().sync.stores_files == ""


# -- devices and the authority --------------------------------------------------


def _cite(ctx, record, **files: tuple[str, bytes]):
    data = {"site": "x", "depth": 1.0}
    for field, (name, content) in files.items():
        if field not in {
            f.field.name
            for f in ctx.schema_svc.collect_fields(ctx.schema_svc.get("encounter"))
        }:
            ctx.schema_svc.add_field("encounter", field, "file")
        data[field] = ctx.file_svc.store_bytes(content, name).to_dict()
    ctx.record_svc.update(str(record.id), data)
    ctx.commit()
    return data


def _stores(authority, accept: str) -> None:
    authority.sync_svc.set_stores_files(accept)


def test_files_of_other_kinds_stay_on_the_device_and_their_records_sync(
    pair, authority
):
    laptop, _, record = pair
    _stores(authority, "image/*")
    laptop.sync_svc.sync()  # learns what the authority stores
    data = _cite(laptop, record, photo=("p.jpg", b"jpeg"), raw=("p.raw", b"raw!"))

    waiting = laptop.sync_svc.files_waiting()
    assert waiting.staying == 1 and waiting.staying_kinds == [".raw"]

    laptop.sync_svc.sync()
    sent = laptop.sync_svc.send_files()
    assert sent.sent == 1 and not sent.owed  # the raw file is not owed
    assert authority.file_svc.exists(data["photo"]["sha256"])
    assert not authority.file_svc.exists(data["raw"]["sha256"])

    here = authority.record_svc.get(str(record.id)).data
    assert here["raw"]["filename"] == "p.raw"  # the record went in full
    assert here["raw"]["location"]["state"] == "kept"
    assert here["raw"]["location"]["reason"] == (
        "Stays on the device that has it: this repo doesn't take .raw files"
    )
    assert laptop.sync_svc.status().files_to_send == 0
    assert laptop.sync_svc.send_files(everything=True).sent == 0


def test_the_authority_refuses_an_upload_of_a_kind_it_doesnt_store(pair, authority):
    """A device that hasn't heard the rule yet sends the file; the authority
    refuses it and the device keeps it, without owing it or failing."""
    laptop, _, record = pair
    laptop.sync_svc.sync()
    data = _cite(laptop, record, raw=("p.raw", b"raw!"))
    laptop.sync_svc.sync()  # the record goes while every file is stored
    _stores(authority, ".csv")
    laptop.sync_repo.set_stores_files("")  # still believes every file is
    laptop.commit()

    sent = laptop.sync_svc.send_files()
    assert sent.sent == 0 and not sent.owed
    assert not authority.file_svc.exists(data["raw"]["sha256"])


def test_a_file_also_cited_under_a_kind_it_stores_still_goes(pair, authority):
    laptop, _, record = pair
    _stores(authority, ".tif")
    laptop.sync_svc.sync()
    ref = laptop.file_svc.store_bytes(b"same", "a.raw").to_dict()
    laptop.schema_svc.add_field("encounter", "raw", "file")
    laptop.schema_svc.add_field("encounter", "tif", "file")
    laptop.record_svc.update(
        str(record.id),
        {"site": "x", "depth": 1.0, "raw": ref, "tif": {**ref, "filename": "a.tif"}},
    )
    laptop.commit()
    laptop.sync_svc.sync()
    assert laptop.sync_svc.send_files().sent == 1
    assert authority.file_svc.exists(ref["sha256"])


def test_a_rule_lifted_lets_the_files_go(pair, authority):
    laptop, _, record = pair
    _stores(authority, "image/*")
    laptop.sync_svc.sync()
    data = _cite(laptop, record, raw=("p.raw", b"raw!"))
    laptop.sync_svc.sync()
    assert laptop.sync_svc.send_files().sent == 0
    _stores(authority, "")
    laptop.sync_svc.sync()
    assert laptop.sync_svc.send_files().sent == 1
    assert authority.file_svc.exists(data["raw"]["sha256"])


# -- over HTTP ------------------------------------------------------------------


@pytest.fixture()
def serving(ctx, client, sign_in_over_http):
    config = load_config()
    config.sync.serve = True
    save_config(config)
    _, invite = ctx.device_keys.invite("laptop")
    ctx.commit()
    headers = {
        "Authorization": f"Bearer {sign_in_over_http(client, invite)}",
        "X-Civex-Protocol": protocol_header(),
    }
    return client, headers


def test_the_setting_is_saved_said_in_hello_and_enforced(serving, ctx, monkeypatch):
    client, headers = serving
    reply = client.patch("/api/remote/authority", json={"stores_files": "image/*, raw"})
    assert reply.status_code == 200
    assert reply.json()["stores_files"] == "image/*,.raw"
    assert (
        client.patch(
            "/api/remote/authority", json={"stores_files": "nonsense/*"}
        ).status_code
        == 422
    )
    client.patch("/api/remote/authority", json={"stores_files": ".csv"})
    hello = client.get("/api/sync/v1/hello", headers=headers).json()
    assert hello["stores_files"] == ".csv"

    from civex.testing import build_study

    record = build_study(ctx)
    ctx.schema_svc.add_field("encounter", "raw", "file")
    ref = ctx.file_svc.store_bytes(b"raw!", "p.raw").to_dict()
    ctx.record_svc.update(str(record.id), {"site": "x", "depth": 1.0, "raw": ref})
    ctx.commit()
    sha = ref["sha256"]

    put = client.put(f"/api/sync/v1/files/{sha}", content=b"raw!", headers=headers)
    assert put.status_code == 415
    assert put.headers["X-Civex-Code"] == "file_not_stored"
    assert "doesn't take .raw files" in put.json()["detail"]

    # A big file in parts, and a direct upload: refused before any byte goes
    # (this drive takes neither, so both are switched on for the check).
    from civex.server.routers import sync_peer
    from civex.services.file_service import FileService

    monkeypatch.setattr(FileService, "takes_parts", property(lambda self: True))
    monkeypatch.setattr(sync_peer, "DIRECT_FILES", next(iter(ctx.features)))
    # (a file the authority doesn't hold yet: one it holds answers 204)
    absent = "cd" * 32
    ctx.schema_svc.add_field("encounter", "raw2", "file")
    ctx.record_svc.update(
        str(record.id),
        {"site": "x", "depth": 1.0, "raw": ref, "raw2": {**ref, "sha256": absent}},
    )
    ctx.commit()
    for path in ("parts", "upload"):
        begun = client.post(
            f"/api/sync/v1/files/{absent}/{path}", json={"size": 4}, headers=headers
        )
        assert begun.status_code == 415, path
        assert begun.headers["X-Civex-Code"] == "file_not_stored"

    pack = client.post(
        "/api/sync/v1/files/pack",
        content=f"{sha} 4\n".encode() + b"raw!",
        headers=headers | {"Content-Type": "application/octet-stream"},
    )
    (answer,) = pack.json()["results"]
    assert answer["stored"] is False and answer["code"] == "file_not_stored"

    # a file no record cites yet is taken: its kind can't be told
    other = client.put(f"/api/sync/v1/files/{'0' * 64}", content=b"", headers=headers)
    assert other.status_code != 415
