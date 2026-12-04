"""Connecting to another server waits for a sync already running (another
window, the app's background sync) and then clears what the old server said a
part at a time: the two never write the same rows at once."""

from __future__ import annotations

import threading
import time

import pytest

from civex.config import load_config_at
from civex.context import build_local_context
from civex.domain.sync import FORGETTING, WAITING, ConnectCancelled
from civex.services import sync_service
from civex.services.sync_lock import sync_lock
from civex.testing.peers import _use, build_study, connect, device


def _service(ctx):
    return object.__getattribute__(ctx.sync_svc, "_svc")


def test_connect_during_a_running_sync_waits_and_does_not_deadlock(
    project, authority, monkeypatch
):
    laptop = device(project, authority, "laptop")
    build_study(laptop)
    connect(laptop)
    for depth in range(5):  # changes waiting to be sent
        laptop.record_svc.add("study", "encounter", {"site": "y", "depth": depth})
    laptop.commit()
    # One user state for both threads (the test wrapper swaps it per call).
    monkeypatch.setenv(
        "CIVEX_USER_STATE", str(object.__getattribute__(laptop.sync_svc, "_state"))
    )
    monkeypatch.setattr(sync_service, "CLEAR_BATCH", 3)  # several parts

    # The running sync stops inside its push until let go.
    transport = laptop._holder["inner"]
    real_push = transport.push
    in_push, release = threading.Event(), threading.Event()

    def held_push(entries):
        in_push.set()
        assert release.wait(30)
        return real_push(entries)

    monkeypatch.setattr(transport, "push", held_push)
    failures: list[BaseException] = []

    def run(work):
        try:
            work()
        except BaseException as e:  # noqa: BLE001 - checked below
            failures.append(e)

    syncing = threading.Thread(target=run, args=(_service(laptop).sync,))
    syncing.start()
    assert in_push.wait(30)

    # Another window on the same project connects to a new server meanwhile.
    other = build_local_context(load_config_at(laptop.config.project_root))
    replacement = project("replacement")
    _, invite = replacement.device_keys.invite("laptop")
    replacement.commit()
    other._holder = {}
    _use(other, replacement)
    phases: list[str] = []
    mode: list[str] = []
    connecting = threading.Thread(
        target=run,
        args=(
            lambda: mode.append(
                other.sync_svc.connect(
                    "https://replacement.test",
                    invite,
                    progress=lambda p: phases.append(p.phase),
                )
            ),
        ),
    )
    try:
        connecting.start()
        deadline = time.monotonic() + 30
        while WAITING not in phases:
            assert time.monotonic() < deadline, "the connect never said it waits"
            time.sleep(0.02)
        time.sleep(0.3)
        assert FORGETTING not in phases  # nothing cleared under the running sync
        assert syncing.is_alive() and not mode
        release.set()
        syncing.join(60)
        connecting.join(120)
        assert not syncing.is_alive() and not connecting.is_alive(), "deadlocked"
        assert failures == []
        assert mode == ["seeded"]
        # Waited first, then cleared what the old server said, a part at a time.
        assert phases.index(WAITING) < phases.index(FORGETTING)
        assert phases.count(FORGETTING) >= 2
        other.commit()
        meta = other.sync_repo.meta()
        assert meta.project_id == replacement.sync_repo.meta().project_id
        # The changes the first sync sent went to the old server, and the new
        # one was filled with everything: both hold them all.
        assert len(authority.record_svc.find("study", "encounter")) == 6
        assert len(replacement.record_svc.find("study", "encounter")) == 6
    finally:
        release.set()
        syncing.join(60)
        connecting.join(60)
        other.close()


def test_connect_stopped_while_waiting_changes_nothing(project, authority):
    laptop = device(project, authority, "laptop")
    build_study(laptop)
    connect(laptop)
    laptop.record_svc.add("study", "encounter", {"site": "y", "depth": 2.0})
    laptop.commit()
    laptop.sync_svc.sync()  # numbered by the old server
    before = laptop.sync_repo.meta()
    numbered = laptop.sync_repo.count_numbered()
    assert numbered > 0
    replacement = project("replacement")
    _, invite = replacement.device_keys.invite("laptop")
    replacement.commit()
    laptop._holder.clear()
    _use(laptop, replacement)
    cancel = threading.Event()

    def told(p):
        if p.phase == WAITING:
            cancel.set()

    with sync_lock(laptop.config.civex_dir):
        with pytest.raises(ConnectCancelled):
            laptop.sync_svc.connect(
                "https://replacement.test", invite, progress=told, cancel=cancel
            )
    laptop.sync_repo.rollback()
    after = laptop.sync_repo.meta()
    assert after.project_id == before.project_id
    assert laptop.sync_repo.count_numbered() == numbered  # all kept
