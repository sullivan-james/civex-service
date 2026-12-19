"""One check decides whether a file transfer is still wanted
(`transfer_gate`), asked at every part boundary by every path that moves a
file's bytes. A setting changed mid-transfer (from another connection, as one
that arrives by sync would be) stops that file at its next part; the others
carry on; nothing stored is removed."""

from __future__ import annotations

import inspect
import io
import logging
import os
import threading
import time
from collections import Counter

import pytest

from civex.config import load_config_at
from civex.context import build_local_context
from civex.domain import sync as sync_domain
from civex.services import sync_service, sync_transport, transfer_budget
from civex.services.sync_transport import HttpSyncTransport
from civex.services.transfer_gate import CANCELLED, HALTED, STOPPING, TransferGate
from civex.services.transfer_holds import DOWN, UP, TransferHolds

from .test_bulk_files import _content, server  # noqa: F401

MiB = 1024 * 1024


@pytest.fixture(autouse=True)
def _budget():
    transfer_budget.reset(128 * MiB)
    yield
    transfer_budget.reset()


def _small_parts(monkeypatch, part: int = 1000) -> None:
    import civex.server.routers.sync_peer as peer

    monkeypatch.setattr(sync_service, "LARGE_FILE_BYTES", 5000)
    monkeypatch.setattr(sync_transport, "PARTS_MIN_BYTES", 5000)
    monkeypatch.setattr(sync_transport, "FILE_PART_BYTES", part)
    monkeypatch.setattr(sync_transport, "FILE_PART_MIN", part)
    monkeypatch.setattr(sync_domain, "FILE_PART_BYTES", part)
    monkeypatch.setattr(peer, "FILE_PART_BYTES", part)
    monkeypatch.setattr(peer, "FILE_PART_MIN", part)


def _other(ctx):
    """A second context on the same project: a change made through it is
    seen by the first only by reading again, as a synced change would be."""
    return build_local_context(load_config_at(ctx.config.project_root))


def _laptop(project, server, files: dict[str, int]):  # noqa: F811
    """A laptop following the authority, one record per file field."""
    from civex.testing.peers import build_study

    url, invite, _ = server
    laptop = project("laptop")
    build_study(laptop)
    shas = {}
    for i, (field, size) in enumerate(files.items()):
        laptop.schema_svc.add_field("encounter", field, "file")
        ref = laptop.file_svc.store_bytes(_content(i, size), f"{field}.bin")
        laptop.record_svc.add(
            "study", "encounter", {"site": f"s{i}", field: ref.to_dict()}
        )
        shas[field] = ref.sha256
    laptop.commit()
    laptop.sync_svc.connect(url, invite)
    laptop.commit()
    laptop.sync_svc.sync()
    return laptop, shas


def _part_spy(monkeypatch, on_part):
    """Every part PUT to the authority: `on_part(sha, number)` first."""
    real = HttpSyncTransport._call

    def call(self, method, path, *args, **kwargs):
        if method == "PUT" and "/parts/" in path:
            sha, number = path.split("/files/")[1].split("/parts/")
            on_part(sha, int(number))
        return real(self, method, path, *args, **kwargs)

    monkeypatch.setattr(HttpSyncTransport, "_call", call)


# -- the gate itself -------------------------------------------------------------


def test_a_gate_with_nothing_to_stop_it_always_says_yes():
    gate = TransferGate()
    assert gate.why_not("a") is None and gate.wanted("a")


def test_halted_is_asked_every_time_and_stopping_is_kept():
    halt = {"on": True}
    asked = {"n": 0}

    def should_stop() -> bool:
        asked["n"] += 1
        return asked["n"] >= 2

    gate = TransferGate(should_stop=should_stop, halted=lambda: halt["on"], every=0)
    assert gate.why_not("a") == HALTED
    halt["on"] = False
    assert gate.why_not("a") is None  # a halt can be lifted
    assert gate.why_not("a") == STOPPING
    assert gate.why_not("a") == STOPPING and asked["n"] == 2  # kept, not asked


def test_files_are_judged_on_the_owning_thread_and_read_elsewhere():
    unwanted: set[str] = set()
    judged: list[int] = []

    def judge(shas):
        judged.append(threading.get_ident())
        return {sha: "kept on devices" for sha in shas if sha in unwanted}

    clock = {"t": 0.0}
    gate = TransferGate(judge=judge, every=1.0, clock=lambda: clock["t"])
    assert gate.why_not("a") is None
    unwanted.add("a")
    assert gate.why_not("a") is None  # not a second later: not asked again
    seen: list[str | None] = []
    clock["t"] = 5.0
    t = threading.Thread(target=lambda: seen.append(gate.why_not("a")))
    t.start()
    t.join()
    assert seen == [None]  # another thread never asks the database
    gate.refresh()
    assert gate.why_not("a") == "kept on devices"
    assert set(judged) == {threading.get_ident()}
    errors: list[BaseException] = []

    def judge_there():
        try:
            gate.judge(["b"])
        except RuntimeError as e:
            errors.append(e)

    t = threading.Thread(target=judge_there)
    t.start()
    t.join()
    assert errors  # judging reads the database: only where the gate was made


# -- uploads ------------------------------------------------------------------


def test_keeping_a_field_on_devices_mid_upload_stops_that_file_at_its_next_part(
    project,
    server,  # noqa: F811
    monkeypatch,
):
    _small_parts(monkeypatch)
    laptop, shas = _laptop(project, server, {"audio": 60_000, "scan": 60_000})
    audio, scan = shas["audio"], shas["scan"]
    parts: Counter[str] = Counter()
    changed = threading.Event()

    lock = threading.Lock()

    def on_part(sha, number):
        with lock:
            parts[sha] += 1
            first = sha == audio and parts[sha] == 3 and not changed.is_set()
        time.sleep(0.02)  # a slow line: the change lands mid-file
        if first:
            other = _other(laptop)
            try:
                other.schema_svc.update_field(
                    "encounter", "audio", restrictions={"upload_to_host": False}
                )
                other.commit()
            finally:
                other.close()
            changed.set()

    _part_spy(monkeypatch, on_part)
    report = laptop.sync_svc.send_files()
    laptop.commit()
    authority = server[2]
    assert changed.is_set()
    assert not authority.file_svc.exists(audio)  # stopped
    assert parts[audio] < 60  # at a part boundary, not at the end
    assert authority.file_svc.exists(scan)  # the other carried on
    assert parts[scan] == 60
    assert report.sent == 1 and audio not in report.owed  # it stays, not owed
    assert laptop.file_svc.exists(audio)  # nothing stored here is removed
    assert laptop.sync_svc.status().files_to_send == 0
    assert transfer_budget.process_budget().in_hand == 0


def test_a_stop_of_one_file_is_not_a_stop_of_the_pass(project, server, monkeypatch):  # noqa: F811
    """The gate's file reason is apart from the pass's: a file no longer
    wanted is settled and the pass goes on to the rest."""
    _small_parts(monkeypatch)
    laptop, shas = _laptop(
        project, server, {"audio": 30_000, "scan": 30_000, "table": 30_000}
    )
    laptop.schema_svc.update_field(
        "encounter", "audio", restrictions={"upload_to_host": False}
    )
    laptop.commit()
    report = laptop.sync_svc.send_files()
    laptop.commit()
    assert not report.stopped and report.sent == 2
    assert not server[2].file_svc.exists(shas["audio"])


# -- downloads ------------------------------------------------------------------


def test_a_collection_set_to_fetch_when_opened_stops_its_download_mid_file(
    project,
    server,  # noqa: F811
    monkeypatch,
):
    url, _, authority = server
    content = _content(0, 40_000)
    laptop, shas = _laptop(project, server, {"scan": 40_000})
    laptop.sync_svc.send_files()
    laptop.commit()
    sha = shas["scan"]
    assert authority.file_svc.retrieve(sha) == content
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    _, invite = authority.device_keys.invite("phone")
    authority.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite) == "joined"
    phone.config.sync.download_files = "all"  # joining sets "opened"
    phone.config_store.save(phone.config)
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    ranges = {"n": 0}
    changed = threading.Event()
    real = HttpSyncTransport._open_range

    lock = threading.Lock()

    def slow(self, sha_, first, last):
        with lock:
            ranges["n"] += 1
            third = ranges["n"] == 3
        time.sleep(0.05)
        if third:
            # The collection's files, from now on fetched only when opened
            # (said through another connection: a settings change elsewhere).
            other = _other(phone)
            try:
                other.sync_svc.set_collection_mode("study", "opened")
            finally:
                other.close()
            changed.set()
        return real(self, sha_, first, last)

    monkeypatch.setattr(HttpSyncTransport, "_open_range", slow)
    report = phone.sync_svc.fetch_files()
    phone.commit()
    assert changed.is_set()
    assert ranges["n"] < 39  # it stopped between ranges
    assert not phone.file_svc.exists(sha)
    # Not the server's fault: not noted as lacking or damaged.
    assert report.absent == [] and report.damaged == []
    # Opened, it still comes (asked for by name).
    monkeypatch.setattr(HttpSyncTransport, "_open_range", real)
    assert phone.sync_svc.fetch_file(sha) is True
    assert phone.file_svc.retrieve(sha) == content


def test_a_stop_mid_stream_is_not_taken_for_a_damaged_file(
    project,
    server,  # noqa: F811
    monkeypatch,
):
    """A download cut short by a pause is left for later: not noted as
    damaged, nor reported to the authority as suspect."""
    url, _, authority = server
    laptop, shas = _laptop(project, server, {"scan": 5000})
    laptop.sync_svc.send_files()
    laptop.commit()
    sha = shas["scan"]
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 1 << 20)
    _, invite = authority.device_keys.invite("phone")
    authority.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite) == "joined"
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    paused = threading.Event()
    real = HttpSyncTransport._open_range

    def slow(self, sha_, first, last):
        paused.set()  # a pause, while the rest of the file streams in
        time.sleep(0.6)
        return real(self, sha_, first, last)

    monkeypatch.setattr(HttpSyncTransport, "_open_range", slow)
    report = phone.sync_svc.fetch_files(shas=[sha], should_stop=paused.is_set)
    phone.commit()
    assert report.stopped
    assert report.damaged == [] and report.absent == []
    assert not phone.file_svc.exists(sha)
    monkeypatch.setattr(HttpSyncTransport, "_open_range", real)
    assert phone.sync_svc.fetch_file(sha) is True


# -- the rule: every path asks, at every boundary ---------------------------------


def test_every_byte_loop_needs_a_stop_it_cannot_leave_out():
    """The loop over an upload's parts takes its stop as a required argument:
    a new caller cannot leave the check out."""
    stop = inspect.signature(sync_transport._in_parts).parameters["stop"]
    assert stop.default is inspect.Parameter.empty


def test_every_path_stops_when_the_gate_says_no(project, server, monkeypatch):  # noqa: F811
    """Each way a file's bytes move, told by its gate that the file is no
    longer wanted, moves none of it (the bucket-direct ways are in
    test_direct_files; a copy and a move in their own tests)."""
    _small_parts(monkeypatch)
    url, _, authority = server
    laptop, shas = _laptop(project, server, {"scan": 20_000, "audio": 3000})
    big, small = shas["scan"], shas["audio"]
    no = TransferGate(cancelled=lambda: {big, small})
    up = laptop.sync_svc.transport()
    try:
        up.gate = no
        with pytest.raises(sync_transport.UploadStopped):  # in parts
            up.upload_file(big, io.BytesIO(laptop.file_svc.retrieve(big)), 20_000)
        data = laptop.file_svc.retrieve(small)
        assert small not in up.upload_pack([(small, io.BytesIO(data), len(data))])
    finally:
        up.close()
    assert not authority.file_svc.exists(big) and not authority.file_svc.exists(small)

    laptop.sync_svc.send_files()
    laptop.commit()
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    _, invite = authority.device_keys.invite("phone")
    authority.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite) == "joined"
    phone.commit()
    down = phone.sync_svc.transport()
    try:
        down.gate = no
        assert down.fetch_file(big) is None  # in ranges
        assert down.fetch_file(small) is None  # whole
        answer = down.fetch_pack([small])
        try:
            assert small not in answer.files
        finally:
            answer.close()
        down.gate = TransferGate()  # the same ways, wanted, move it
        got = down.fetch_file(big)
        assert got is not None
        got.close()
    finally:
        down.close()


def test_every_path_asks_the_gate_at_every_part(project, server, monkeypatch):  # noqa: F811
    """Counted where it is asked: an upload in parts and a download in ranges
    ask the one check at least once a part."""
    _small_parts(monkeypatch)
    asked: Counter[str] = Counter()
    real = TransferGate.why_not

    def why_not(self, sha):
        asked[sha] += 1
        return real(self, sha)

    monkeypatch.setattr(TransferGate, "why_not", why_not)
    laptop, shas = _laptop(project, server, {"scan": 20_000})
    sha = shas["scan"]
    laptop.sync_svc.send_files()
    laptop.commit()
    assert asked[sha] >= 20  # 20 parts up
    asked.clear()

    url, _, authority = server
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    _, invite = authority.device_keys.invite("phone")
    authority.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite) == "joined"
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    assert phone.sync_svc.fetch_files(shas=[sha]).fetched == 1
    assert asked[sha] >= 19  # 20 ranges down: asked between them


def test_a_stopped_part_loop_gives_everything_back():
    transfer_budget.reset(5000)
    gate = TransferGate(judge=lambda shas: {"f": "no"})
    with pytest.raises(sync_transport.UploadStopped):
        sync_transport._in_parts(
            io.BytesIO(b"x" * 5000),
            5000,
            1000,
            set(),
            lambda n, d: None,
            gate.checker("f"),
        )
    assert transfer_budget.process_budget().in_hand == 0


# -- a person cancelling --------------------------------------------------------


def test_cancels_are_kept_in_a_file_that_may_be_missing_or_broken(tmp_path):
    from civex.services.transfer_holds import DOWN, UP, TransferHolds

    holds = TransferHolds(tmp_path)
    assert holds.held(UP) == frozenset()  # no file: nothing held
    assert holds.hold(UP, ["a", "b"]) == 2
    assert holds.hold(DOWN, ["c"]) == 1
    other = TransferHolds(tmp_path)  # another process sees it
    assert other.held(UP) == {"a", "b"} and other.held(DOWN) == {"c"}
    assert other.release(UP, ["a"]) == 1
    assert holds.held(UP) == {"b"}
    assert holds.release(DOWN) == 1 and holds.held(DOWN) == frozenset()
    (tmp_path / "cancelled_transfers.json").write_text("{not json")
    assert holds.held(UP) == frozenset()  # broken: nothing held, no failure
    assert not list(tmp_path.glob(".*.tmp"))  # written whole, nothing left


def test_cancelling_an_upload_stops_it_at_its_next_part_until_sent_again(
    project,
    server,  # noqa: F811
    monkeypatch,
):
    _small_parts(monkeypatch)
    laptop, shas = _laptop(project, server, {"audio": 60_000, "scan": 60_000})
    audio, scan = shas["audio"], shas["scan"]
    parts: Counter[str] = Counter()
    lock = threading.Lock()
    cancelled = threading.Event()

    def on_part(sha, number):
        with lock:
            parts[sha] += 1
            first = sha == audio and parts[sha] == 3 and not cancelled.is_set()
        time.sleep(0.02)
        if first:
            other = _other(laptop)  # the app or the CLI, apart
            try:
                assert other.sync_svc.cancel_files([audio]).changed == 1
            finally:
                other.close()
            cancelled.set()

    _part_spy(monkeypatch, on_part)
    report = laptop.sync_svc.send_files()
    laptop.commit()
    authority = server[2]
    assert cancelled.is_set()
    assert not authority.file_svc.exists(audio) and parts[audio] < 60
    assert authority.file_svc.exists(scan)  # the other carried on
    assert audio not in report.owed and laptop.file_svc.exists(audio)
    status = laptop.sync_svc.status()
    assert (status.files_cancelled_up, status.files_to_send) == (1, 0)
    # The next pass leaves it be; sending it again sends it.
    assert laptop.sync_svc.send_files().sent == 0
    assert laptop.sync_svc.send_again([]).changed == 0  # a plain send: kept
    assert laptop.sync_svc.send_files().sent == 0
    assert laptop.sync_svc.send_again([audio]).changed == 1
    assert laptop.sync_svc.send_files().sent == 1
    laptop.commit()
    assert authority.file_svc.exists(audio)
    assert laptop.sync_svc.status().files_cancelled_up == 0


def test_stop_all_holds_what_is_queued_and_later_files_still_go(
    project,
    server,  # noqa: F811
):
    laptop, shas = _laptop(project, server, {"audio": 3000, "scan": 3000})
    assert laptop.sync_svc.stop_all_files() == (2, 0)
    assert laptop.sync_svc.send_files().sent == 0
    ref = laptop.file_svc.store_bytes(b"added later", "later.bin")
    laptop.record_svc.add("study", "encounter", {"site": "z", "scan": ref.to_dict()})
    laptop.commit()
    report = laptop.sync_svc.send_files()
    laptop.commit()
    assert report.sent == 1 and server[2].file_svc.exists(ref.sha256)
    assert not any(server[2].file_svc.exists(s) for s in shas.values())


def test_opening_a_file_lifts_a_cancelled_download(project, server):  # noqa: F811
    url, _, authority = server
    laptop, shas = _laptop(project, server, {"scan": 3000})
    laptop.sync_svc.send_files()
    laptop.commit()
    sha = shas["scan"]
    _, invite = authority.device_keys.invite("phone")
    authority.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite) == "joined"
    phone.config.sync.download_files = "all"
    phone.config_store.save(phone.config)
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    change = phone.sync_svc.cancel_files([sha, "f" * 64])  # not here: a download
    assert (change.changed, change.unknown) == (1, ["f" * 64])
    assert phone.sync_svc.fetch_files().fetched == 0
    assert phone.sync_svc.status().files_cancelled_down == 1
    assert phone.sync_svc.fetch_file(sha) is True  # opened: it comes
    assert phone.sync_svc.status().files_cancelled_down == 0


def test_the_cancel_routes_need_a_project_that_follows_a_server(client):
    for path, body in (
        ("/api/remote/files/cancel", {"sha256": ["a" * 64]}),
        ("/api/remote/files/stop", {}),
        ("/api/remote/files/fetch", {}),
        ("/api/remote/files/send", {}),
    ):
        assert client.post(path, json=body).status_code == 400, path


# -- review: the holds file, the gate's bookkeeping, a lifted cancel -------------


def _hold_many(path, prefix: str, n: int) -> None:
    holds = TransferHolds(path)
    for i in range(n):
        holds.hold(UP, [f"{prefix}{i}"])


def test_cancels_made_at_the_same_time_are_all_kept(tmp_path):
    """Threads with their own holds objects, and another process, change the
    file at once: no cancel is lost and no temporary file is left."""
    import subprocess
    import sys

    other = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys\n"
            "from civex.services.transfer_holds import UP, TransferHolds\n"
            "h = TransferHolds(sys.argv[1])\n"
            "for i in range(40): h.hold(UP, [f'p-{i}'])\n",
            str(tmp_path),
        ]
    )
    workers = [
        threading.Thread(target=_hold_many, args=(tmp_path, f"t{t}-", 40))
        for t in range(4)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    try:
        assert other.wait(timeout=60) == 0
    finally:
        if other.poll() is None:
            other.kill()
    assert len(TransferHolds(tmp_path).held(UP)) == 200
    assert not list(tmp_path.glob(".*.tmp"))


def test_a_broken_cancels_file_is_kept_aside_not_written_over(tmp_path):
    holds = TransferHolds(tmp_path)
    (tmp_path / "cancelled_transfers.json").write_text("{not json")
    assert holds.hold(DOWN, ["x"]) == 1
    assert (tmp_path / "cancelled_transfers.broken").read_text() == "{not json"
    assert holds.held(DOWN) == {"x"}


def test_a_cancels_file_that_cannot_be_read_is_not_written_over(tmp_path, monkeypatch):
    from pathlib import Path

    holds = TransferHolds(tmp_path)
    holds.hold(UP, ["a"])
    real = Path.read_text

    def unreadable(self, *args, **kwargs):
        if self.name == "cancelled_transfers.json":
            raise PermissionError("locked")
        return real(self, *args, **kwargs)

    (tmp_path / "cancelled_transfers.json").touch()  # changed: read again
    monkeypatch.setattr(Path, "read_text", unreadable)
    with pytest.raises(PermissionError):
        holds.hold(UP, ["b"])
    monkeypatch.undo()
    assert holds.held(UP) == {"a"}  # what was there stays


def test_a_judged_file_is_not_judged_again_at_its_first_part():
    calls = []

    def judge(shas):
        calls.append(list(shas))
        return {}

    gate = TransferGate(judge=judge, clock=lambda: 100.0)
    gate.refresh()  # a regular look, just now: the next is not yet due
    assert gate.judge(["a", "b"]) == {}
    assert gate.unwanted("a") is None and gate.unwanted("b") is None
    assert calls == [["a", "b"]]


def test_a_failing_look_is_logged_and_stops_nothing(caplog):
    def judge(shas):
        raise RuntimeError("database gone")

    gate = TransferGate(judge=judge, every=0.0)
    with caplog.at_level(logging.WARNING, logger="civex.services.transfer_gate"):
        assert gate.why_not("a") is None
    assert "still wanted" in caplog.text


def test_a_files_stop_holds_for_the_attempt_once_set():
    held: set[str] = {"a"}
    gate = TransferGate(cancelled=lambda: held)
    stop = gate.stop_for("a")
    assert stop.is_set()
    held.clear()  # lifted while the attempt runs
    assert stop.is_set()
    assert not gate.stop_for("a").is_set()  # the next attempt goes


def test_a_cancel_lifted_mid_download_leaves_no_broken_file(
    project,
    server,  # noqa: F811
    monkeypatch,
):
    """Cancelled at one range and lifted at a later one, the download is not
    taken for the file (nor for damage): it comes whole on the next pass."""
    url, _, authority = server
    content = _content(0, 40_000)
    laptop, shas = _laptop(project, server, {"scan": 40_000})
    laptop.sync_svc.send_files()
    laptop.commit()
    sha = shas["scan"]
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    _, invite = authority.device_keys.invite("phone")
    authority.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite) == "joined"
    phone.config.sync.download_files = "all"
    phone.config_store.save(phone.config)
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    asked = {"n": 0}
    lock = threading.Lock()
    real = TransferGate.why_not

    def why_not(self, sha_):
        # Cancelled at one check and lifted by the next: the shortest cancel.
        with lock:
            asked["n"] += sha_ == sha
            once = sha_ == sha and asked["n"] == 5
        return CANCELLED if once else real(self, sha_)

    monkeypatch.setattr(TransferGate, "why_not", why_not)
    report = phone.sync_svc.fetch_files()
    phone.commit()
    assert asked["n"] >= 5
    assert report.damaged == [] and report.absent == []
    assert not phone.file_svc.exists(sha)  # what came is not taken for it
    monkeypatch.setattr(TransferGate, "why_not", real)
    phone.sync_svc.fetch_files()
    phone.commit()
    assert phone.file_svc.retrieve(sha) == content


def test_a_cancelled_file_that_goes_anyway_drops_its_cancel(
    project,
    server,  # noqa: F811
    monkeypatch,
):
    """Cancelled after its last part left, the file still arrives: the
    cancel, with nothing left to hold, is dropped."""
    _small_parts(monkeypatch)
    laptop, shas = _laptop(project, server, {"scan": 6000})
    sha = shas["scan"]

    def on_part(sha_, number):
        if number == 6:
            TransferHolds(laptop.config.civex_dir).hold(UP, [sha_])

    _part_spy(monkeypatch, on_part)
    assert laptop.sync_svc.send_files().sent == 1
    laptop.commit()
    assert server[2].file_svc.exists(sha)
    assert laptop.sync_svc.cancelled()[0] == frozenset()


def test_cancelled_downloads_are_counted_in_a_few_queries_for_many(
    project,
    server,  # noqa: F811
):
    url, _, authority = server
    laptop, shas = _laptop(project, server, {"scan": 3000})
    laptop.sync_svc.send_files()
    laptop.commit()
    _, invite = authority.device_keys.invite("phone")
    authority.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite) == "joined"
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    many = [f"{i:064x}" for i in range(1200)] + [shas["scan"]]
    TransferHolds(phone.config.civex_dir).hold(DOWN, many)
    assert phone.sync_svc.cancelled_counts() == (0, 1)  # only one is cited


def test_every_file_a_pack_brought_is_let_go_by_the_gate(
    project,
    server,  # noqa: F811
    monkeypatch,
):
    """Files that come down in a pack are forgotten by the gate once settled,
    as those fetched alone are: what it keeps stays as small as what moves."""
    url, _, authority = server
    laptop, shas = _laptop(project, server, {"a": 2000, "b": 2000, "c": 2000})
    laptop.sync_svc.send_files()
    laptop.commit()
    _, invite = authority.device_keys.invite("phone")
    authority.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite) == "joined"
    phone.config.sync.download_files = "all"
    phone.config_store.save(phone.config)
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    packs: list[list[str]] = []
    real_pack = HttpSyncTransport.fetch_pack
    gates: list[TransferGate] = []

    def fetch_pack(self, shas_, stop=None):
        packs.append(list(shas_))
        gates.append(self.gate)
        return real_pack(self, shas_, stop)

    monkeypatch.setattr(HttpSyncTransport, "fetch_pack", fetch_pack)
    assert phone.sync_svc.fetch_files().fetched == 3
    assert sorted(s for p in packs for s in p) == sorted(shas.values())
    assert not gates[0]._watched and not gates[0]._known  # noqa: SLF001


def test_send_now_leaves_cancels_be_unless_asked(project, server, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from civex.server.app import create_app
    from civex.services.sync_jobs import sync_jobs

    monkeypatch.setattr(sync_jobs, "send_now", lambda *a, **k: None)
    monkeypatch.setattr(sync_jobs, "fetch_now", lambda *a, **k: None)
    laptop, shas = _laptop(project, server, {"scan": 3000})
    sha = shas["scan"]
    monkeypatch.chdir(laptop.config.project_root)
    client = TestClient(create_app(), raise_server_exceptions=False)
    r = client.post("/api/remote/files/cancel", json={"sha256": [sha.upper()]})
    assert r.status_code == 200 and r.json() == {"cancelled": 1, "unknown": []}
    r = client.post("/api/remote/files/send", json={})
    assert r.status_code == 202 and r.json()["lifted"] == 0
    assert laptop.sync_svc.cancelled()[0] == {sha}
    r = client.post("/api/remote/files/send", json={"sha256": ["e" * 64]})
    assert r.json()["unknown"] == ["e" * 64]
    r = client.post("/api/remote/files/send", json={"cancelled": True})
    assert r.json()["lifted"] == 1
    assert laptop.sync_svc.cancelled()[0] == frozenset()
    r = client.post("/api/remote/files/cancel", json={"sha256": ["nope"]})
    assert r.status_code in (400, 422)


def test_the_cli_names_hashes_that_matched_nothing(project, server, monkeypatch):  # noqa: F811
    from typer.testing import CliRunner

    from civex.main import app

    laptop, shas = _laptop(project, server, {"scan": 3000})
    monkeypatch.chdir(laptop.config.project_root)
    runner = CliRunner()
    out = runner.invoke(app, ["sync", "cancel", shas["scan"], "d" * 64])
    assert out.exit_code == 0, out.output
    assert "Cancelled 1" in out.output and "dddddddddddd" in out.output
    bad = runner.invoke(app, ["sync", "send", "nope"])
    assert bad.exit_code != 0 and "Traceback" not in bad.output
    assert laptop.sync_svc.cancelled()[0] == {shas["scan"]}


# -- the holds file on Windows and under load ------------------------------------


def test_reading_cancels_never_waits_for_a_change(tmp_path, monkeypatch):
    """`held` is asked at every part: a change in progress elsewhere (even a
    slow one) does not hold it up."""
    from civex.services import transfer_holds

    holds = TransferHolds(tmp_path)
    holds.hold(UP, ["a"])
    writing, finish = threading.Event(), threading.Event()
    real = transfer_holds.TransferHolds._write

    def slow_write(self, held):
        writing.set()
        finish.wait(10)
        real(self, held)

    monkeypatch.setattr(transfer_holds.TransferHolds, "_write", slow_write)
    changer = threading.Thread(target=lambda: TransferHolds(tmp_path).hold(UP, ["b"]))
    changer.start()
    assert writing.wait(5)
    began = time.monotonic()
    assert holds.held(UP) == {"a"}  # the last answer, at once
    assert time.monotonic() - began < 0.5
    finish.set()
    changer.join(10)
    assert holds.held(UP) == {"a", "b"}


def test_a_rename_refused_for_a_moment_is_tried_again(tmp_path, monkeypatch):
    """Windows refuses to rename over a file another process has open."""
    from civex.services import transfer_holds
    from civex.domain.exceptions import TransferHoldsBusyError

    holds = TransferHolds(tmp_path)
    holds.hold(UP, ["a"])
    real = os.replace
    refusals = {"n": 2}

    def replace(src, dst):
        if refusals["n"] > 0:
            refusals["n"] -= 1
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(transfer_holds.os, "replace", replace)
    assert holds.hold(UP, ["b"]) == 1
    refusals["n"] = 100  # refused throughout: nothing changed, ask again
    with pytest.raises(TransferHoldsBusyError):
        holds.hold(UP, ["c"])
    monkeypatch.setattr(transfer_holds.os, "replace", real)
    assert TransferHolds(tmp_path).held(UP) == {"a", "b"}
    assert not list(tmp_path.glob(".*.tmp"))


def test_a_change_waits_a_bounded_time_for_the_lock(tmp_path, monkeypatch):
    from civex.services import transfer_holds
    from civex.domain.exceptions import TransferHoldsBusyError

    monkeypatch.setattr(transfer_holds, "LOCK_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(transfer_holds, "_try_lock", lambda f: False)
    began = time.monotonic()
    with pytest.raises(TransferHoldsBusyError):
        TransferHolds(tmp_path).hold(UP, ["a"])
    assert time.monotonic() - began < 2


def test_the_windows_lock_is_tried_without_blocking(tmp_path, monkeypatch):
    """With `msvcrt` standing in: a busy lock (`LK_NBLCK` refused) is tried
    again, never taken with the blocking `LK_LOCK`, and let go after."""
    import sys
    import types

    from civex.services import transfer_holds

    calls: list[int] = []
    busy = {"n": 3}

    def locking(fd, mode, nbytes):
        calls.append(mode)
        if mode == fake.LK_NBLCK and busy["n"] > 0:
            busy["n"] -= 1
            raise OSError("locked")

    fake = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, LK_LOCK=1, locking=locking)
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    monkeypatch.setattr(transfer_holds, "_WINDOWS", True)
    assert TransferHolds(tmp_path).hold(DOWN, ["a"]) == 1
    assert calls == [2, 2, 2, 2, 0]  # three refusals, the lock, its release
    assert fake.LK_LOCK not in calls


def test_a_change_in_the_same_clock_tick_is_still_seen(tmp_path, monkeypatch):
    """Another process's change can leave the file's stat as it was (same
    size, a coarse clock): while the file is that fresh, it is read again."""
    from civex.services import transfer_holds

    holds = TransferHolds(tmp_path)
    holds.hold(UP, ["a" * 64])
    assert holds.held(UP) == {"a" * 64}
    path = tmp_path / "cancelled_transfers.json"
    frozen = os.stat(path)
    real_stat = os.stat
    path.write_text(path.read_text().replace("a" * 64, "b" * 64))

    def stat(p, *args, **kwargs):
        return frozen if str(p) == str(path) else real_stat(p, *args, **kwargs)

    monkeypatch.setattr(transfer_holds.os, "stat", stat)
    assert holds.held(UP) == {"b" * 64}
