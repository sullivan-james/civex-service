"""One check decides whether a file transfer is still wanted
(`transfer_gate`), asked at every part boundary by every path that moves a
file's bytes. A setting changed mid-transfer (from another connection, as one
that arrives by sync would be) stops that file at its next part; the others
carry on; nothing stored is removed."""

from __future__ import annotations

import inspect
import io
import threading
import time
from collections import Counter

import pytest

from civex.config import load_config_at
from civex.context import build_local_context
from civex.domain import sync as sync_domain
from civex.services import sync_service, sync_transport, transfer_budget
from civex.services.sync_transport import HttpSyncTransport
from civex.services.transfer_gate import HALTED, STOPPING, TransferGate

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
    """The loop over an upload's parts takes its stop as a required argument;
    a download asks the transport's gate when no stop is given; a copy and a
    move ask their gate. A new path that leaves the check out fails here or in
    the counts below."""
    stop = inspect.signature(sync_transport._in_parts).parameters["stop"]
    assert stop.default is inspect.Parameter.empty
    src = inspect.getsource(HttpSyncTransport)
    # Every call of the part loop passes the gate's check for that file.
    calls = src.count("_in_parts(")
    assert calls == src.count("self.gate.checker(sha256)") >= 2
    assert "self.gate.stop_for(sha256)" in inspect.getsource(
        HttpSyncTransport.fetch_file
    )
    from civex import store_copy
    from civex.services import transfer_engine

    assert "gate.why_not" in inspect.getsource(store_copy.copy_objects)
    assert "self.gate.why_not" in inspect.getsource(transfer_engine._Run.check_stop)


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
                assert other.sync_svc.cancel_files([audio]) == 1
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
    assert laptop.sync_svc.send_again() == 1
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
    assert phone.sync_svc.cancel_files([sha]) == 1  # not here: a download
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
