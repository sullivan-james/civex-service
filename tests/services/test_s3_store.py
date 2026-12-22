"""Files in a bucket (`[store.s3]`): the same project, records and history,
with its bytes in S3 instead of on drives. One logical volume that is always
online, the same inventory, no drive management, and files that go straight
between the browser or a device and the bucket when the store hands out URLs."""

from __future__ import annotations

import hashlib
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from civex.testing.fake_s3 import FakeS3
from fastapi.testclient import TestClient

from civex.config import (
    S3_VOLUME,
    Config,
    DBConfig,
    S3Config,
    StoreConfig,
    load_config_at,
    parse_config,
    render_config,
)
from civex.context import build_local_context, make_store
from civex.domain import features
from civex.domain.exceptions import FeatureUnavailableError
from civex.project import local_features, scaffold_project
from civex.repositories.local.file_store import VolumeAwareFileObjectStore
from civex.repositories.protocols import ObjectStore, VolumeStore
from civex.repositories.s3 import store as s3_module
from civex.repositories.s3.store import S3ObjectStore
from civex.server.app import create_app

CFG = S3Config(bucket="b", prefix="projects/p1")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture()
def fake() -> FakeS3:
    s3 = FakeS3(serve=True)
    yield s3
    s3.close()


@pytest.fixture()
def s3_project(tmp_path: Path, fake: FakeS3, monkeypatch: pytest.MonkeyPatch):
    """A project in a folder whose files are in a (fake) bucket."""
    root = tmp_path / "bucketed"
    scaffold_project(root)
    toml = root / "_civex" / "config.toml"
    toml.write_text(
        toml.read_text() + '\n[store.s3]\nbucket = "b"\nprefix = "projects/p1"\n'
    )
    monkeypatch.setattr(s3_module, "boto_client", lambda cfg: fake)
    monkeypatch.chdir(root)
    return root


# -- the settings --------------------------------------------------------------


def test_the_s3_settings_round_trip(tmp_path: Path):
    config = Config(
        project_root=tmp_path,
        db=DBConfig(url="sqlite:///x.db"),
        store=StoreConfig(
            volumes={},
            volume_queue=[],
            s3=S3Config(
                bucket="b",
                prefix="p",
                region="eu-west-2",
                endpoint="http://127.0.0.1:9000",
                profile="lab",
                direct=False,
            ),
        ),
    )
    text = render_config(config)
    again = parse_config(tomllib.loads(text), tmp_path)
    assert again.store_config.s3 == config.store_config.s3
    # The volumes a bucketed project doesn't use are the usual default.
    assert list(again.store_config.volumes) == ["default"]


def test_a_bucketed_project_has_no_drives_and_offers_direct_files(s3_project):
    config = load_config_at(s3_project)
    offered = local_features(config)
    assert features.VOLUMES not in offered
    assert features.DIRECT_FILES in offered
    assert features.LOCAL_WORKFLOWS in offered
    config.store_config.s3.direct = False
    assert features.DIRECT_FILES not in local_features(config)
    assert local_features(Config(tmp := s3_project, DBConfig("sqlite:///x"))) == (
        features.LOCAL_FEATURES
    )
    assert tmp == s3_project


def test_the_store_follows_the_settings(s3_project, tmp_path: Path):
    assert isinstance(make_store(load_config_at(s3_project)), S3ObjectStore)
    plain = tmp_path / "plain"
    scaffold_project(plain)
    assert isinstance(make_store(load_config_at(plain)), VolumeAwareFileObjectStore)
    # Both are object stores; only drives are a volume store.
    assert isinstance(make_store(load_config_at(plain)), VolumeStore)
    assert not isinstance(make_store(load_config_at(s3_project)), VolumeStore)


# -- the store on its own ------------------------------------------------------


def test_bytes_are_kept_once_under_their_hash(fake: FakeS3):
    store = S3ObjectStore(CFG, client=fake)
    ref = store.put(b"hello", "greeting.txt")
    again = store.put(b"hello", "other.txt")
    assert ref.sha256 == again.sha256 == _sha(b"hello")
    assert ref.volume == S3_VOLUME
    assert list(fake.objects) == [
        ("b", f"projects/p1/{ref.sha256[:2]}/{ref.sha256[2:]}")
    ]
    assert store.get(ref.sha256) == b"hello"
    assert store.exists(ref.sha256) and not store.exists("0" * 64)
    assert store.size_of(ref.sha256) == 5 and store.size_of("0" * 64) is None
    with pytest.raises(FileNotFoundError):
        store.get("0" * 64)
    with store.open(ref.sha256) as f:
        assert f.read(2) == b"he"
        f.seek(0)
        assert f.read() == b"hello"
    assert store.delete(ref.sha256) is True
    assert store.delete(ref.sha256) is False
    assert not store.exists(ref.sha256)


def test_a_stream_and_a_path_are_hashed_on_the_way_in(fake: FakeS3, tmp_path: Path):
    import asyncio

    store = S3ObjectStore(CFG, client=fake)

    async def chunks():
        yield b"abc"
        yield b""
        yield b"def"

    ref = asyncio.run(store.put_stream(chunks(), "s.bin"))
    assert (ref.sha256, ref.size) == (_sha(b"abcdef"), 6)
    assert store.get(ref.sha256) == b"abcdef"
    path = tmp_path / "f.bin"
    path.write_bytes(b"from disk")
    ref2 = store.put_path(path)
    assert ref2.filename == "f.bin" and store.get(ref2.sha256) == b"from disk"
    ref3 = store.put_chunks(iter([b"ch", b"unks"]), "c.bin")
    assert store.get(ref3.sha256) == b"chunks"
    assert not list(Path(__import__("tempfile").gettempdir()).glob("civex-s3-*"))


def test_it_is_one_volume_that_is_always_online(fake: FakeS3):
    store = S3ObjectStore(CFG, client=fake)
    ref = store.put(b"x", "x")
    assert store.volume_names() == [S3_VOLUME]
    assert store.volume_status(S3_VOLUME).writable
    assert not store.volume_status("archive").reachable
    assert store.homes() == {}
    assert store.readable_first(["s3", "s3"]) == ["s3"]
    assert store.locate_volumes([ref.sha256, "0" * 64]) == {
        ref.sha256: S3_VOLUME,
        "0" * 64: None,
    }
    assert store.offline_location(ref.sha256) is None
    [copy] = store.copies_of(ref.sha256)
    assert copy.volume == S3_VOLUME and copy.present and copy.network
    assert copy.path.startswith("s3://b/projects/p1/")
    assert store.copies_of("0" * 64) == []


def test_a_clean_up_lists_the_bucket_and_frees_abandoned_uploads(fake: FakeS3):
    store = S3ObjectStore(CFG, client=fake)
    refs = [store.put(bytes([n]) * 3, f"{n}") for n in range(5)]
    fake.objects[("b", "projects/p1/not-an-object")] = (
        b"?",
        fake.objects[next(iter(fake.objects))][1],
    )
    listed = sorted(o.sha256 for o in store.iter_objects())
    assert listed == sorted(r.sha256 for r in refs)  # paged, foreign keys skipped
    fake.create_multipart_upload("b", "projects/p1/aa/" + "b" * 62)
    assert store.sweep_stale_scratch(3600, dry_run=True) == 0
    fake.age_uploads(7200)
    assert store.sweep_stale_scratch(3600, dry_run=True) == 1
    assert store.sweep_stale_scratch(3600) == 1 and fake.uploads == {}
    with store.gc_lock():
        with pytest.raises(Exception, match="already running"):
            with store.gc_lock():
                pass


def test_the_bucket_being_unreachable_is_said_in_civex_terms(fake: FakeS3):
    from civex.domain.exceptions import VolumeUnavailableError

    def down(*a, **k):
        raise ConnectionError("no route to host")

    fake.put_object = down  # type: ignore[method-assign]
    store = S3ObjectStore(CFG, client=fake)
    with pytest.raises(VolumeUnavailableError, match="can't be reached"):
        store.put(b"x", "x")


# -- with the inventory ---------------------------------------------------------


def test_the_inventory_answers_where_without_asking_the_bucket(s3_project):
    ctx = build_local_context(load_config_at(s3_project))
    try:
        fake = ctx.file_svc._store.client  # type: ignore[attr-defined]
        ref = ctx.file_svc.store_bytes(b"inventoried", "i.bin")
        ctx.commit()
        fake.calls.clear()
        assert ctx.file_svc.exists(ref.sha256)
        assert ctx.file_svc.size_of(ref.sha256) == len(b"inventoried")
        assert ctx.file_svc._store.copies([ref.sha256]) == {ref.sha256: [("s3", 11)]}
        assert fake.calls == []  # not one head or get
        # A record's file is stamped with the one volume, online.
        ctx.schema_svc.create("doc")
        ctx.schema_svc.add_field("doc", "scan", "file")
        ctx.collection_svc.create("study")
        record = ctx.record_svc.add("study", "doc", {"scan": ref.to_dict()})
        ctx.commit()
        shown = ctx.record_svc.get(str(record.id))
        location = shown.data["scan"]["location"]
        assert (location["volume"], location["state"], location["available"]) == (
            "s3",
            "online",
            True,
        )
    finally:
        ctx.close()


def test_reconcile_and_verify_check_what_is_in_the_bucket(s3_project):
    ctx = build_local_context(load_config_at(s3_project))
    try:
        store = ctx.file_svc._store
        fake = store.client
        good = ctx.file_svc.store_bytes(b"good", "g")
        ctx.commit()
        # Two objects nothing here wrote: one whose bytes match its key, one
        # whose don't (a buggy uploader), and one gone from the bucket.
        honest = _sha(b"honest")
        fake.objects[("b", store.key_of(honest))] = (
            b"honest",
            fake.objects[("b", store.key_of(good.sha256))][1],
        )
        liar = _sha(b"what it claims")
        fake.objects[("b", store.key_of(liar))] = (
            b"something else",
            fake.objects[("b", store.key_of(good.sha256))][1],
        )
        vanished = ctx.file_svc.store_bytes(b"vanished", "v")
        ctx.commit()
        fake.objects.pop(("b", store.key_of(vanished.sha256)))

        assert store.reconcile_inventory() == {"added_or_updated": 3, "removed": 1}
        assert not store.exists(vanished.sha256)
        assert store.exists(honest) and store.exists(liar)

        assert store.verify() == [liar]
        assert not store.exists(liar) and ("b", store.key_of(liar)) not in fake.objects
        assert store.exists(honest) and store.verify() == []  # now verified, once
        # GC runs the same, through the one clean-up service.
        report = ctx.gc_svc.run(dry_run=False, grace_days=0)
        assert report.errors == []
    finally:
        ctx.close()


# -- straight to and from the bucket -----------------------------------------


UP = "0123456789abcdef0123456789abcdef"  # an upload id
UP2 = "fedcba9876543210fedcba9876543210"


def _send_parts(target, data: bytes) -> list:
    """PUT `data` to a multipart target's URLs; the parts as sent."""
    from civex.domain.dtos import UploadedPart

    parts = []
    for part in target.parts:
        piece = data[
            (part.number - 1) * target.part_size : part.number * target.part_size
        ]
        with urllib.request.urlopen(_signed(part.url, {}, piece)) as answer:
            parts.append(UploadedPart(part.number, answer.headers["ETag"]))
    return parts


def _staged(fake: FakeS3) -> list[str]:
    return [
        k for _, k in fake.objects if "/incoming/" in k or k.startswith("incoming/")
    ]


def test_a_small_file_is_staged_checked_by_the_bucket_then_promoted(fake: FakeS3):
    store = S3ObjectStore(CFG, client=fake)
    data = b"straight in"
    sha = _sha(data)
    target = store.upload_target(UP, len(data), sha)
    assert target is not None and not target.multipart
    assert set(target.headers) == {"x-amz-checksum-sha256"}
    # Staged under the upload id, never the file's own key.
    assert f"/incoming/{UP}" in target.url and sha[2:] not in target.url
    urllib.request.urlopen(_signed(target.url, target.headers, data)).close()
    # Wrong bytes under that URL are refused by storage itself.
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(_signed(target.url, target.headers, b"wrong"))
    assert refused.value.code == 400

    fake.calls.clear()
    ref = store.complete_upload(UP, len(data), sha, "s.bin")
    assert ref.sha256 == sha and store.get(sha) == data
    # The bucket's own full-object checksum vouched for it: nothing read back.
    assert "get_object" not in fake.calls[: fake.calls.index("copy_object")]
    assert _staged(fake) == []
    # Asked again (an answer lost on the way): the same answer, nothing more.
    assert store.complete_upload(UP, len(data), sha, "s.bin") == ref
    # Direct is a setting: off, nothing is handed out and files are streamed.
    quiet = S3ObjectStore(S3Config(bucket="b", direct=False), client=fake)
    assert quiet.upload_target(UP, 1, sha) is None and quiet.download_url(sha) is None


def test_a_file_in_parts_is_read_back_before_it_is_promoted(
    fake: FakeS3, monkeypatch: pytest.MonkeyPatch, s3_project
):
    monkeypatch.setattr(s3_module, "PART_SIZE", 1024**2)
    ctx = build_local_context(load_config_at(s3_project))
    try:
        store = ctx.file_svc._store
        data = bytes(range(256)) * 8192 + b"tail"  # 2 MiB and a bit: three parts
        sha = _sha(data)
        target = store.upload_target(UP, len(data), parts=True)
        assert target.multipart and target.part_size == 1024**2
        assert [p.number for p in target.parts] == [1, 2, 3]
        parts = _send_parts(target, data)
        ref = store.complete_upload(
            UP, len(data), sha, "big.bin", target.upload_id, parts
        )
        ctx.commit()
        assert ref.size == len(data) and store.get(sha) == data
        # Checked as a whole before it was kept: nothing left to verify later.
        from civex.repositories.local import inventory

        assert inventory.unverified(ctx._session, "s3", "", 10) == []
        assert _staged(fake) == [] and not fake.uploads
        # Asked again: the same, whatever storage says of the finished upload.
        again = store.complete_upload(
            UP, len(data), sha, "big.bin", target.upload_id, parts
        )
        assert again == ref
    finally:
        ctx.close()


def test_wrong_bytes_never_reach_the_file_s_key(fake: FakeS3, s3_project):
    """Parts carry no checksum: bytes that don't hash to the file are refused
    at the read-back and dropped, and the file's key is never written."""
    ctx = build_local_context(load_config_at(s3_project))
    try:
        store = ctx.file_svc._store
        data = b"the real thing"
        sha = _sha(data)
        target = store.upload_target(UP, len(data), parts=True)
        parts = _send_parts(target, b"something else")
        with pytest.raises(Exception, match="doesn't match its hash"):
            store.complete_upload(UP, len(data), sha, "x", target.upload_id, parts)
        assert ("b", store.key_of(sha)) not in fake.objects
        assert _staged(fake) == [] and not store.exists(sha)
        # A size that doesn't match what was promised is refused and dropped.
        t = store.upload_target(UP2, 5, _sha(b"short"))
        urllib.request.urlopen(_signed(t.url, t.headers, b"short")).close()
        with pytest.raises(Exception, match="not the 99 announced"):
            store.complete_upload(UP2, 99, _sha(b"short"), "x")
        assert _staged(fake) == [] and not store.exists(_sha(b"short"))
    finally:
        ctx.close()


def test_a_bucket_that_keeps_no_checksum_has_its_upload_read_back(fake: FakeS3):
    fake.keeps_checksums = False
    store = S3ObjectStore(CFG, client=fake)
    data = b"read me back"
    sha = _sha(data)
    target = store.upload_target(UP, len(data), sha)
    urllib.request.urlopen(_signed(target.url, target.headers, data)).close()
    fake.calls.clear()
    store.complete_upload(UP, len(data), sha, "x")
    assert fake.calls.index("get_object") < fake.calls.index("copy_object")
    assert store.get(sha) == data


def test_a_big_file_is_promoted_by_a_copy_in_parts(fake: FakeS3, monkeypatch):
    monkeypatch.setattr(s3_module, "SINGLE_PUT_MAX", 10)  # S3's 5 GiB, scaled
    monkeypatch.setattr(s3_module, "COPY_PART_SIZE", 1024**2)
    monkeypatch.setattr(s3_module, "PART_SIZE", 1024**2)
    store = S3ObjectStore(CFG, client=fake)
    data = bytes(range(256)) * 8192 + b"tail"
    sha = _sha(data)
    target = store.upload_target(UP, len(data), parts=True)
    parts = _send_parts(target, data)
    store.complete_upload(UP, len(data), sha, "big", target.upload_id, parts)
    assert "upload_part_copy" in fake.calls and "copy_object" not in fake.calls
    assert store.get(sha) == data and _staged(fake) == []


def _signed(url: str, headers: dict[str, str], data: bytes):
    request = urllib.request.Request(url, data=data, method="PUT")
    for name, value in headers.items():
        request.add_header(name, value)
    return request


def test_a_download_url_names_the_file(fake: FakeS3):
    store = S3ObjectStore(CFG, client=fake)
    ref = store.put(b"named", "n")
    url = store.download_url(ref.sha256, "Scan 1.png")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert query["response-content-disposition"].startswith(
        'attachment; filename="Scan 1.png"'
    )
    with urllib.request.urlopen(url) as answer:
        assert answer.read() == b"named"
        assert "Scan 1.png" in answer.headers["Content-Disposition"]


def test_what_a_real_presigned_put_signs_is_what_the_target_carries():
    """boto3 signs exactly the headers the uploader must send: the target's
    `headers` are those (bar `host`), or S3 would refuse the PUT."""
    import boto3
    from botocore.config import Config as BotoConfig

    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
        config=BotoConfig(signature_version="s3v4"),
    )
    store = S3ObjectStore(S3Config(bucket="b", prefix="p"), client=client)
    sha = _sha(b"abc")
    target = store.upload_target(UP, 3, sha)
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(target.url).query))
    signed = set(query["X-Amz-SignedHeaders"].split(";"))
    assert signed == {"host", *target.headers}
    assert urllib.parse.urlsplit(target.url).path.endswith(f"/p/incoming/{UP}")


# -- the project as a whole -------------------------------------------------------


def test_a_bucketed_project_offers_no_drive_management(s3_project):
    ctx = build_local_context(load_config_at(s3_project))
    try:
        with pytest.raises(FeatureUnavailableError):
            ctx.store_svc
        with pytest.raises(FeatureUnavailableError):
            ctx.transfer_svc
        assert ctx.file_svc.local_path("0" * 64) is None
        assert ctx.file_access_svc.list_exports() == []
        from civex.domain.file_access import FileSelection

        with pytest.raises(FeatureUnavailableError):
            ctx.file_access_svc.export_managed(FileSelection(), "x", mode="copy")
    finally:
        ctx.close()


def test_the_api_redirects_downloads_to_the_bucket_and_hides_drives(s3_project):
    client = TestClient(create_app(), raise_server_exceptions=False)
    ctx = build_local_context(load_config_at(s3_project))
    try:
        ref = ctx.file_svc.store_bytes(b"served", "s.txt")
        ctx.commit()
    finally:
        ctx.close()
    offered = client.get("/api/status/features").json()["features"]
    assert "direct_files" in offered and "volumes" not in offered
    # `civex serve` includes every router; a project with no drives answers
    # that it doesn't do that, in plain words, and the app hides the pages.
    answer = client.get("/api/store/volumes")
    assert answer.status_code == 501
    assert answer.json()["detail"] == features.unavailable_message(features.VOLUMES)

    answer = client.get(
        f"/api/files/{ref.sha256}?filename=s.txt", follow_redirects=False
    )
    assert answer.status_code == 307
    where = answer.headers["location"]
    assert "response-content-disposition" in where
    with urllib.request.urlopen(where) as storage:
        assert storage.read() == b"served"
    # The app's check before a download is a HEAD, answered here, not by storage.
    assert client.head(f"/api/files/{ref.sha256}").status_code == 200
    assert client.head(f"/api/files/{'0' * 64}").status_code == 404
    # A file the bucket hasn't got is a 404 here, not a redirect to one there.
    assert (
        client.get(f"/api/files/{'0' * 64}", follow_redirects=False).status_code == 404
    )
    # Uploads through the API still work (hashed here, then put in the bucket).
    up = client.put("/api/files/stream?filename=u.bin", content=b"uploaded")
    assert up.status_code == 201 and up.json()["volume"] == "s3"
    # A zip is made by streaming from the bucket.
    plan = client.post(
        "/api/file-access/zip",
        json={"selection": {"record_ids": []}, "allow_partial": True},
    )
    assert plan.status_code in (200, 409, 422)  # the shape is checked elsewhere


def test_without_direct_the_api_streams_the_bytes(s3_project, fake: FakeS3):
    toml = s3_project / "_civex" / "config.toml"
    toml.write_text(toml.read_text() + "direct = false\n")
    client = TestClient(create_app(), raise_server_exceptions=False)
    up = client.put("/api/files/stream?filename=u.bin", content=b"streamed back")
    sha = up.json()["sha256"]
    assert "direct_files" not in client.get("/api/status/features").json()["features"]
    answer = client.get(f"/api/files/{sha}?filename=u.bin", follow_redirects=False)
    assert answer.status_code == 200 and answer.content == b"streamed back"
    assert answer.headers["content-disposition"].startswith(
        'attachment; filename="u.bin"'
    )


def test_the_object_store_protocol_is_what_the_services_see():
    """Every service but the drive ones types against `ObjectStore`, so a
    store that isn't drives (the bucket) satisfies them; the bucket store
    has every method of the protocol."""
    missing = [
        name
        for name in dir(ObjectStore)
        if not name.startswith("_") and not hasattr(S3ObjectStore, name)
    ]
    assert missing == []


# -- credentials from named environment variables -----------------------------


def _key_of(client) -> tuple[str, str | None]:
    creds = client._request_signer._credentials
    return creds.access_key, creds.token


def test_named_env_keys_beat_the_profile(monkeypatch):
    monkeypatch.setenv("FP_A_KEY", "AKIAAAAA")
    monkeypatch.setenv("FP_A_SECRET", "secret-a")
    monkeypatch.setenv("FP_A_TOKEN", "tok-a")
    cfg = S3Config(
        bucket="b",
        profile="no-such-profile",
        access_key_env="FP_A_KEY",
        secret_key_env="FP_A_SECRET",
        session_token_env="FP_A_TOKEN",
    )
    # The profile does not exist: it is never consulted.
    assert _key_of(s3_module.boto_client(cfg)) == ("AKIAAAAA", "tok-a")


@pytest.mark.parametrize("missing", ["FP_B_KEY", "FP_B_SECRET", "FP_B_TOKEN"])
def test_a_named_variable_that_is_unset_or_empty_is_an_error(monkeypatch, missing):
    from civex.domain.exceptions import ConfigError

    for var in ("FP_B_KEY", "FP_B_SECRET", "FP_B_TOKEN"):
        monkeypatch.setenv(var, "v-should-not-leak")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAFALLBACK")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "fallback")
    for how in (monkeypatch.delenv, lambda v: monkeypatch.setenv(v, "")):
        how(missing)
        cfg = S3Config(
            bucket="b",
            access_key_env="FP_B_KEY",
            secret_key_env="FP_B_SECRET",
            session_token_env="FP_B_TOKEN",
        )
        with pytest.raises(ConfigError, match=missing) as err:
            s3_module.boto_client(cfg)
        assert "v-should-not-leak" not in str(err.value)
        monkeypatch.setenv(missing, "v-should-not-leak")


def test_access_and_secret_names_come_together():
    from civex.domain.exceptions import ConfigError

    with pytest.raises(ConfigError):
        s3_module.boto_client(S3Config(bucket="b", access_key_env="X"))


def test_two_configs_hold_two_credential_sets_without_touching_the_environment(
    monkeypatch,
):
    import os

    monkeypatch.setenv("FP_1_KEY", "AKIAONE")
    monkeypatch.setenv("FP_1_SECRET", "s1")
    monkeypatch.setenv("FP_2_KEY", "AKIATWO")
    monkeypatch.setenv("FP_2_SECRET", "s2")
    before = dict(os.environ)
    one = S3Config(
        bucket="b",
        region="eu-west-2",
        endpoint="http://127.0.0.1:9000",
        access_key_env="FP_1_KEY",
        secret_key_env="FP_1_SECRET",
    )
    two = S3Config(
        bucket="b",
        region="eu-west-2",
        endpoint="http://127.0.0.1:9000",
        access_key_env="FP_2_KEY",
        secret_key_env="FP_2_SECRET",
    )
    c1, c2 = s3_module.boto_client(one), s3_module.boto_client(two)
    assert _key_of(c1)[0] == "AKIAONE" and _key_of(c2)[0] == "AKIATWO"
    for client, key in ((c1, "AKIAONE"), (c2, "AKIATWO")):
        url = client.generate_presigned_url(
            "get_object", Params={"Bucket": "b", "Key": "k"}, ExpiresIn=60
        )
        assert f"Credential={key}%2F" in url
    assert dict(os.environ) == before


def test_buckets_with_different_credential_variables_are_not_one_account():
    from civex.store_copy import _same_account

    def store(**kw):
        s = S3ObjectStore.__new__(S3ObjectStore)
        s._injected = False
        s._cfg = S3Config(bucket="b", **kw)
        return s

    assert _same_account(store(access_key_env="A"), store(access_key_env="A"))
    assert not _same_account(store(access_key_env="A"), store(access_key_env="B"))


def test_the_env_names_round_trip_through_config(tmp_path: Path):
    config = Config(
        project_root=tmp_path,
        db=DBConfig(url="sqlite:///x.db"),
        store=StoreConfig(
            volumes={},
            volume_queue=[],
            s3=S3Config(
                bucket="b",
                access_key_env="K",
                secret_key_env="S",
                session_token_env="T",
            ),
        ),
    )
    again = parse_config(tomllib.loads(render_config(config)), tmp_path)
    assert again.store_config.s3 == config.store_config.s3


def test_one_client_is_kept_for_a_config_and_its_credentials(monkeypatch):
    import threading

    built = []
    real = s3_module._build_client
    monkeypatch.setattr(
        s3_module, "_build_client", lambda cfg: built.append(cfg) or real(cfg)
    )
    monkeypatch.setenv("FP_K_KEY", "AKIAKEEP")
    monkeypatch.setenv("FP_K_SECRET", "keep")
    cfg = S3Config(
        bucket="kept", access_key_env="FP_K_KEY", secret_key_env="FP_K_SECRET"
    )
    got: list = []
    threads = [
        threading.Thread(target=lambda: got.append(s3_module.boto_client(cfg)))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(built) == 1 and all(c is got[0] for c in got)
    # Another bucket or prefix on the same endpoint and credentials shares it
    # (a client is not tied to a bucket: one per repo would be 0.3 s each, and
    # a cache that overflowed past 64 active repos); changed credentials, or
    # another endpoint, are another.
    other = S3Config(
        bucket="other",
        prefix="repo_1",
        access_key_env="FP_K_KEY",
        secret_key_env="FP_K_SECRET",
    )
    assert s3_module.boto_client(other) is got[0]
    elsewhere = S3Config(
        bucket="kept",
        endpoint="http://127.0.0.1:9",
        access_key_env="FP_K_KEY",
        secret_key_env="FP_K_SECRET",
    )
    assert s3_module.boto_client(elsewhere) is not got[0]
    monkeypatch.setenv("FP_K_KEY", "AKIAROTATED")
    rotated = s3_module.boto_client(cfg)
    assert rotated is not got[0] and _key_of(rotated)[0] == "AKIAROTATED"


def test_the_client_has_timeouts_adaptive_retries_and_a_pool_for_the_workers(
    monkeypatch,
):
    monkeypatch.setenv("FP_T_KEY", "AKIATIME")
    monkeypatch.setenv("FP_T_SECRET", "time")
    client = s3_module.boto_client(
        S3Config(
            bucket="t",
            endpoint="http://127.0.0.1:9",
            region="us-east-1",
            access_key_env="FP_T_KEY",
            secret_key_env="FP_T_SECRET",
        )
    )
    config = client.meta.config
    assert config.connect_timeout == s3_module.S3_CONNECT_TIMEOUT_SECONDS
    assert config.read_timeout == s3_module.S3_READ_TIMEOUT_SECONDS
    assert config.max_pool_connections == s3_module.S3_POOL_CONNECTIONS
    assert config.retries["mode"] == "adaptive"


def test_the_client_cache_drops_the_least_recently_used_not_the_oldest(monkeypatch):
    monkeypatch.setattr(s3_module, "_CLIENTS_MAX", 3)
    monkeypatch.setattr(s3_module, "_CLIENTS", s3_module.OrderedDict())
    monkeypatch.setattr(s3_module, "_build_client", lambda cfg: object())

    def cfg(name: str) -> S3Config:
        return S3Config(bucket="b", endpoint=f"http://{name}.invalid")

    first = s3_module.boto_client(cfg("a"))
    for name in "bc":
        s3_module.boto_client(cfg(name))
    assert s3_module.boto_client(cfg("a")) is first  # used again: now the newest
    s3_module.boto_client(cfg("d"))  # over the limit: "b" goes, not "a"
    assert s3_module.boto_client(cfg("a")) is first
    assert s3_module.client_key(cfg("b")) not in s3_module._CLIENTS


def test_a_client_being_built_holds_up_only_callers_who_want_that_one(monkeypatch):
    import threading
    import time

    monkeypatch.setattr(s3_module, "_CLIENTS", s3_module.OrderedDict())
    started, release = threading.Event(), threading.Event()

    def build(cfg):
        if cfg.endpoint == "http://slow.invalid":
            started.set()
            release.wait(10)
        return object()

    monkeypatch.setattr(s3_module, "_build_client", build)
    fast = S3Config(bucket="b", endpoint="http://fast.invalid")
    s3_module.boto_client(fast)
    slow = threading.Thread(
        target=lambda: s3_module.boto_client(
            S3Config(bucket="b", endpoint="http://slow.invalid")
        )
    )
    slow.start()
    try:
        assert started.wait(5)
        began = time.monotonic()
        s3_module.boto_client(fast)  # a hit, while another client is being made
        s3_module.boto_client(S3Config(bucket="b", endpoint="http://other.invalid"))
        assert time.monotonic() - began < 1.0
    finally:
        release.set()
        slow.join(10)


def test_a_bucket_that_stays_busy_is_a_busy_error_and_a_refusal_is_not(
    fake: FakeS3, monkeypatch: pytest.MonkeyPatch
):
    from civex.domain.exceptions import BucketBusyError, VolumeUnavailableError

    monkeypatch.setattr(s3_module, "_sleep", lambda s: None)
    store = S3ObjectStore(S3Config(bucket="lab"), client=fake)
    fake.fail_next("head_object", "SlowDown", times=20)
    with pytest.raises(BucketBusyError) as busy:
        store._call(fake.head_object, Bucket="lab", Key="k")
    assert busy.value.retry_after == s3_module.S3_BUSY_RETRY_AFTER_SECONDS
    assert isinstance(busy.value, VolumeUnavailableError)  # (callers that catch it)
    fake.faults.clear()
    fake.fail_next("head_object", "AccessDenied", times=20)
    with pytest.raises(VolumeUnavailableError) as refused:
        store._call(fake.head_object, Bucket="lab", Key="k")
    assert not isinstance(refused.value, BucketBusyError)


def test_a_direct_upload_never_replaces_or_removes_a_stored_file(
    fake: FakeS3, monkeypatch: pytest.MonkeyPatch, s3_project
):
    """A device that may write but not read a file is offered an upload for it
    like for a missing one: what it sends is staged and checked, and a file
    already held is never touched, whatever arrived."""
    monkeypatch.setattr(s3_module, "PART_SIZE", 1024**2)
    ctx = build_local_context(load_config_at(s3_project))
    try:
        store = ctx.file_svc._store
        data = bytes(range(256)) * 8192 + b"tail"
        sha = _sha(data)
        ctx.file_svc.store_bytes(data, "big.bin")
        ctx.commit()
        stored = fake.objects[("b", store.key_of(sha))]

        target = store.upload_target(UP, len(data), parts=True)
        junk = _send_parts(target, b"x" * len(data))
        with pytest.raises(Exception, match="doesn't match its hash"):
            store.complete_upload(UP, len(data), sha, "big.bin", target.upload_id, junk)
        assert (
            fake.objects[("b", store.key_of(sha))] is stored and store.get(sha) == data
        )
        assert not fake.uploads and _staged(fake) == []

        # The right bytes, again: held already, so only the staging goes.
        target = store.upload_target(UP2, len(data), parts=True)
        parts = _send_parts(target, data)
        fake.calls.clear()
        store.complete_upload(UP2, len(data), sha, "big.bin", target.upload_id, parts)
        assert "copy_object" not in fake.calls and "upload_part_copy" not in fake.calls
        assert fake.objects[("b", store.key_of(sha))] is stored
        assert _staged(fake) == []
    finally:
        ctx.close()


def test_the_web_app_sends_a_big_file_straight_to_the_bucket(
    s3_project, fake: FakeS3, monkeypatch: pytest.MonkeyPatch
):
    """The app asks for a target, PUTs the parts to the bucket, then finishes
    with the ticket and the hash it worked out: checked, then stored; a wrong
    hash, a forged ticket or a stop store nothing."""
    monkeypatch.setattr(s3_module, "PART_SIZE", 1024**2)
    client = TestClient(create_app(), raise_server_exceptions=False)
    data = bytes(range(256)) * 8192 + b"tail"
    sha = _sha(data)

    def begin():
        answer = client.post("/api/files/uploads", json={"size": len(data)})
        assert answer.status_code == 200, answer.text
        got = answer.json()
        assert len(got["parts"]) == 3 and got["part_size"] == 1024**2
        return got

    def send(target, content: bytes) -> list[dict]:
        parts = []
        for part in target["parts"]:
            n, size = part["number"], target["part_size"]
            piece = content[(n - 1) * size : n * size]
            with urllib.request.urlopen(_signed(part["url"], {}, piece)) as answer:
                parts.append({"number": n, "etag": answer.headers["ETag"]})
        return parts

    # A hash that isn't the bytes': refused, nothing stored.
    target = begin()
    parts = send(target, data)
    wrong = client.post(
        "/api/files/uploads/complete",
        json={"ticket": target["ticket"], "sha256": _sha(b"no"), "parts": parts},
    )
    assert wrong.status_code == 422 and _staged(fake) == []
    assert ("b", f"projects/p1/{sha[:2]}/{sha[2:]}") not in fake.objects

    # A ticket changed by the caller is no ticket.
    target = begin()
    forged = target["ticket"][:-2] + ("AA" if target["ticket"][-2:] != "AA" else "BB")
    refused = client.post(
        "/api/files/uploads/complete",
        json={"ticket": forged, "sha256": sha, "parts": send(target, data)},
    )
    assert refused.status_code == 422
    # Stopped: the parts and what was staged go.
    stop = client.post("/api/files/uploads/abort", json={"ticket": target["ticket"]})
    assert stop.status_code == 204 and not fake.uploads and _staged(fake) == []

    target = begin()
    parts = send(target, data)
    done = client.post(
        "/api/files/uploads/complete",
        json={
            "ticket": target["ticket"],
            "sha256": sha,
            "filename": "big.bin",
            "parts": parts,
        },
    )
    assert done.status_code == 201, done.text
    assert done.json()["sha256"] == sha and done.json()["size"] == len(data)
    assert fake.objects[("b", f"projects/p1/{sha[:2]}/{sha[2:]}")][0] == data
    assert _staged(fake) == []
    again = client.post(
        "/api/files/uploads/complete",
        json={"ticket": target["ticket"], "sha256": sha, "parts": parts},
    )
    assert again.status_code == 201 and again.json()["sha256"] == sha

    # And onto a record's file field, as the bytes would have gone.
    ctx = build_local_context(load_config_at(s3_project))
    try:
        from civex.testing import build_study

        record = build_study(ctx)
        ctx.schema_svc.add_field("encounter", "raw", "file")
        ctx.commit()
    finally:
        ctx.close()
    attached = client.post(
        f"/api/records/{record.id}/files/raw/stored",
        json={"sha256": sha, "filename": "big.bin"},
    )
    assert attached.status_code == 200, attached.text
    assert attached.json()["data"]["raw"]["sha256"] == sha
    missing = client.post(
        f"/api/records/{record.id}/files/raw/stored",
        json={"sha256": _sha(b"never sent"), "filename": "x"},
    )
    assert missing.status_code == 404


def test_without_direct_the_app_is_told_to_send_through_civex(s3_project):
    toml = s3_project / "_civex" / "config.toml"
    toml.write_text(toml.read_text() + "direct = false\n")
    client = TestClient(create_app(), raise_server_exceptions=False)
    assert client.post("/api/files/uploads", json={"size": 10}).status_code == 501
