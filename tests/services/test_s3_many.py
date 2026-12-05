"""Many objects at once in a bucket: a bucket on hard disks answers each
request in a fixed time whatever its size, so civex sends them side by side
(bounded), records them on its own thread, and sends again after a pause when
the bucket says to slow down or a request times out."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from civex.config import S3Config, StoreConfig, VolumeConfig
from civex.context import copy_objects
from civex.db.models import Base, StoredObject
from civex.domain.exceptions import ValidationError, VolumeUnavailableError
from civex.repositories.local.file_store import VolumeAwareFileObjectStore
from civex.repositories.s3 import store as s3_module
from civex.repositories.s3.store import S3ObjectStore, StagedUpload
from civex.testing.fake_s3 import FakeS3, ReadTimeoutError


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture(autouse=True)
def no_pauses(monkeypatch: pytest.MonkeyPatch):
    paused: list[float] = []
    monkeypatch.setattr(s3_module, "_sleep", paused.append)
    return paused


def _bucket(fake: FakeS3, name: str = "b", session=None, **kw) -> S3ObjectStore:
    return S3ObjectStore(
        S3Config(bucket=name, prefix="p", **kw), session=session, client=fake
    )


def _drive(root: Path, session: Session | None = None) -> VolumeAwareFileObjectStore:
    (root / "objects").mkdir(parents=True, exist_ok=True)
    vol = VolumeConfig(name="main", path=str(root / "objects"))
    cfg = StoreConfig(volumes={"main": vol}, volume_queue=["main"])
    return VolumeAwareFileObjectStore(cfg, root, session=session)


def _recorded(session: Session) -> set[str]:
    session.flush()
    return {r.sha256 for r in session.query(StoredObject).all()}


def _files(n: int, size: int = 300) -> list[bytes]:
    return [os.urandom(size) for _ in range(n)]


def test_store_many_sends_side_by_side_and_records_on_its_thread(session):
    fake = FakeS3()
    fake.delay = 0.02
    store = _bucket(fake, session=session)
    data = _files(40)
    began = time.monotonic()
    stored = store.store_many((_sha(d), len(d), d) for d in data)
    took = time.monotonic() - began
    assert stored == [_sha(d) for d in data]
    assert 1 < fake.peak_in_flight <= s3_module.S3_WORKERS
    assert took < 40 * fake.delay / 2  # far quicker than one after another
    assert _recorded(session) == {_sha(d) for d in data}
    # Held now: a second run sends nothing.
    fake.calls.clear()
    assert store.store_many((_sha(d), len(d), d) for d in data) == []
    assert "put_object" not in fake.calls


def test_slow_down_and_timeouts_are_sent_again_after_a_pause(session, no_pauses):
    fake = FakeS3()
    store = _bucket(fake, session=session)
    data = b"a busy bucket"
    fake.fail_next("put_object", "SlowDown", times=2)
    fake.fail_next("head_object", ReadTimeoutError("read timed out"))
    store.put(data, "x")
    assert fake.calls.count("put_object!") == 2
    assert store.get(_sha(data)) == data
    assert no_pauses[1] > no_pauses[0] / 2  # it backs off (jittered doubling)
    detached = store.detached()
    assert detached.size_of(_sha(data)) == len(data)  # the HEAD after a timeout
    assert fake.calls.count("head_object!") == 1


def test_a_bucket_that_keeps_saying_slow_down_fails_the_call():
    fake = FakeS3()
    store = _bucket(fake)
    fake.fail_next("put_object", "SlowDown", times=s3_module.S3_TRIES)
    with pytest.raises(VolumeUnavailableError):
        store.put(b"never", "x")
    assert fake.calls.count("put_object!") == s3_module.S3_TRIES


def test_a_refusal_is_not_sent_again():
    fake = FakeS3()
    store = _bucket(fake)
    fake.fail_next("put_object", "AccessDenied")
    with pytest.raises(VolumeUnavailableError):
        store.put(b"no", "x")
    assert fake.calls.count("put_object!") == 1


def test_many_at_once_with_slow_downs_on_the_way(session):
    fake = FakeS3()
    fake.delay = 0.005
    store = _bucket(fake, session=session)
    data = _files(30)
    fake.fail_next("put_object", "SlowDown", times=5)
    store.store_many((_sha(d), len(d), d) for d in data)
    assert _recorded(session) == {_sha(d) for d in data}
    for d in data:
        assert store.get(_sha(d)) == d


def test_exists_and_sizes_without_an_inventory_ask_side_by_side():
    fake = FakeS3()
    fake.delay = 0.01
    store = _bucket(fake)
    data = _files(20)
    for d in data:
        store.put(d, "x")
    fake.peak_in_flight = 0
    wanted = [_sha(d) for d in data] + [_sha(b"not there")]
    assert store.exists_many(wanted) == {_sha(d) for d in data}
    assert store.sizes_of(wanted) == {_sha(d): len(d) for d in data}
    assert fake.peak_in_flight > 1


def test_sizes_of_asks_the_bucket_only_for_what_the_inventory_lacks(session):
    fake = FakeS3()
    store = _bucket(fake, session=session)
    known, unknown = b"in the inventory", b"only in the bucket"
    store.put(known, "k")
    store.detached().put(unknown, "u")
    fake.calls.clear()
    assert store.sizes_of([_sha(known), _sha(unknown)]) == {
        _sha(known): len(known),
        _sha(unknown): len(unknown),
    }
    assert fake.calls.count("head_object") == 1


def _stage(fake: FakeS3, store: S3ObjectStore, data: bytes) -> StagedUpload:
    upload_id = os.urandom(16).hex()
    fake.put_object(
        Bucket="b", Key=store.staging_key(upload_id), Body=data, ChecksumSHA256=None
    )
    return StagedUpload(upload_id, len(data), _sha(data), "f")


def test_many_uploads_are_finished_at_once_each_answered(session):
    fake = FakeS3()
    store = _bucket(fake, session=session)
    data = _files(12)
    staged = [_stage(fake, store, d) for d in data]
    # One promised a size it didn't send, one names other content.
    wrong_size = StagedUpload(
        staged[3].upload_id, staged[3].size + 1, staged[3].sha256, "f"
    )
    other = _stage(fake, store, b"other bytes")
    wrong_hash = StagedUpload(other.upload_id, other.size, _sha(b"not it"), "f")
    asked = [*staged[:3], wrong_size, *staged[4:], wrong_hash]
    fake.delay = 0.01
    answers = store.complete_uploads(asked)
    assert fake.peak_in_flight > 1
    assert isinstance(answers[3], ValidationError)
    assert isinstance(answers[-1], ValidationError)
    good = [d for i, d in enumerate(data) if i != 3]
    assert [a.sha256 for a in answers if not isinstance(a, Exception)] == [
        _sha(d) for d in good
    ]
    assert _recorded(session) == {_sha(d) for d in good}
    assert not [k for _, k in fake.objects if "/incoming/" in k]
    assert _sha(b"not it") not in _recorded(session)
    # Asked again: the same answers, nothing copied twice.
    fake.calls.clear()
    again = store.complete_uploads([staged[0], staged[1]])
    assert [a.sha256 for a in again] == [staged[0].sha256, staged[1].sha256]
    assert "copy_object" not in fake.calls


def test_upload_targets_begin_their_multipart_uploads_side_by_side(monkeypatch):
    fake = FakeS3()
    fake.delay = 0.01
    store = _bucket(fake, direct=True)
    monkeypatch.setattr(s3_module, "MULTIPART_MIN", 100)
    wanted = [(os.urandom(16).hex(), 1000, None) for _ in range(10)]
    targets = store.upload_targets(wanted)
    assert all(t is not None and t.upload_id for t in targets)
    assert fake.calls.count("create_multipart_upload") == 10
    assert fake.peak_in_flight > 1


def test_read_many_reads_ahead_in_order_within_its_budget():
    fake = FakeS3()
    fake.delay = 0.01
    store = _bucket(fake)
    data = _files(20, 1000)
    for d in data:
        store.put(d, "x")
    fake.peak_in_flight = 0
    asked = [(_sha(d), len(d)) for d in data] + [(_sha(b"gone"), 4)]
    got = []
    for sha, reader in store.read_many(asked, workers=8, budget=4000):
        got.append((sha, reader.read() if reader is not None else None))
    assert got == [(_sha(d), d) for d in data] + [(_sha(b"gone"), None)]
    # 4 files' worth of budget: never more than 4 (plus the one handed over).
    assert 1 < fake.peak_in_flight <= 5


def test_a_lane_keeps_its_memory_within_its_budget(session):
    fake = FakeS3()
    fake.delay = 0.01
    store = _bucket(fake, session=session)
    lane = store.lane(workers=8, budget=1000)
    sent: list[str] = []
    for d in _files(30, 300):
        while not lane.room(len(d)):
            oldest = lane.oldest()
            assert oldest is not None
            oldest.result()
            sent += lane.settled()
        lane.send(_sha(d), len(d), d)
        sent += lane.settled()
    sent += lane.finish()
    assert len(sent) == 30
    assert lane.peak_bytes <= 1000
    assert len(_recorded(session)) == 30


def test_copy_objects_moves_many_at_once_bucket_to_bucket(session):
    fake_a, fake_b = FakeS3(), FakeS3()
    a = _bucket(fake_a, "a")
    b = _bucket(fake_b, "b", session, profile="other")  # streamed, not copied
    data = _files(24)
    for d in data:
        a.put(d, "x")
    fake_a.delay = fake_b.delay = 0.01
    commits: list[int] = []
    progress: list[tuple[int, int]] = []
    res = copy_objects(
        a,
        b,
        [_sha(d) for d in data] + [_sha(b"absent")],
        commit=lambda: commits.append(1),
        on_progress=lambda done, total: progress.append((done, total)),
    )
    assert res.copied == 24 and res.absent == [_sha(b"absent")]
    assert res.methods == {"stream": 24}
    assert fake_b.peak_in_flight > 1
    assert progress[-1] == (25, 25) and len(commits) == 24
    assert _recorded(session) == {_sha(d) for d in data}
    for d in data:
        assert b.get(_sha(d)) == d


def test_copy_objects_one_at_a_time_when_asked(session):
    fake_a, fake_b = FakeS3(), FakeS3()
    a, b = _bucket(fake_a, "a"), _bucket(fake_b, "b", session, profile="other")
    data = _files(6)
    for d in data:
        a.put(d, "x")
    fake_b.delay = 0.005
    copy_objects(a, b, [_sha(d) for d in data], workers=1)
    assert fake_b.peak_in_flight == 1


def test_copy_objects_drive_and_bucket_both_ways_at_once(tmp_path, session):
    drive = _drive(tmp_path / "d", session)
    fake = FakeS3()
    bucket = _bucket(fake, session=session)
    data = _files(10)
    for d in data:
        drive.put(d, "x")
    fake.delay = 0.01
    res = copy_objects(drive, bucket, [_sha(d) for d in data])
    assert res.copied == 10 and fake.peak_in_flight > 1
    other = _drive(tmp_path / "e", session)
    fake.peak_in_flight = 0
    res = copy_objects(bucket, other, [_sha(d) for d in data])
    assert res.copied == 10 and fake.peak_in_flight > 1
    for d in data:
        assert other.get(_sha(d)) == d


def test_wrong_bytes_in_a_bucket_never_reach_a_drive_under_that_name(tmp_path):
    fake = FakeS3()
    bucket = _bucket(fake)
    sha = _sha(b"what it should be")
    fake.put_object(Bucket="b", Key=bucket.key_of(sha), Body=b"what it is!!!!!!!!")
    drive = _drive(tmp_path / "d")
    with pytest.raises(ValidationError):
        copy_objects(bucket, drive, [sha])
    assert not drive.exists(sha)


def test_copy_objects_holds_at_most_its_budget_in_memory(session, monkeypatch):
    monkeypatch.setattr(s3_module, "S3_BUFFER_BYTES", 3 * 1000)
    fake_a, fake_b = FakeS3(), FakeS3()
    a, b = _bucket(fake_a, "a"), _bucket(fake_b, "b", session, profile="other")
    data = _files(20, 1000)
    for d in data:
        a.put(d, "x")
    fake_b.delay = 0.01
    copy_objects(a, b, [_sha(d) for d in data])
    # Each holds its 1000 bytes while it goes: three at once at most.
    assert 1 < fake_b.peak_in_flight <= 3


def test_a_big_file_down_to_a_drive_is_copied_alone(tmp_path, session, monkeypatch):
    monkeypatch.setattr(s3_module, "S3_BUFFER_FILE_MAX", 500)
    fake = FakeS3()
    bucket = _bucket(fake, session=session)
    data = _files(6, 1000)
    for d in data:
        bucket.put(d, "x")
    fake.delay = 0.005
    fake.peak_in_flight = 0
    drive = _drive(tmp_path / "d", session)
    res = copy_objects(bucket, drive, [_sha(d) for d in data])
    assert res.copied == 6
    assert fake.peak_in_flight == 1  # never held in memory side by side
    for d in data:
        assert drive.get(_sha(d)) == d
