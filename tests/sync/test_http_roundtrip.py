"""The real client against the real server over a socket: what the Loopback
tests can't show (headers, status mapping, file upload and download)."""

from __future__ import annotations

import os
from dataclasses import replace
from collections.abc import Iterator
from pathlib import Path

import pytest

from civex import keys
from civex.config import load_config, save_config
from civex.domain.sync import SyncError, session_answer
from civex.services import sync_transport
from civex.services.device_keys import DeviceKeys

from civex.testing import serve, snapshots
from civex.testing.convergence import populate


@pytest.fixture()
def server(project, tmp_path: Path) -> Iterator[tuple[str, str, object]]:
    authority = project("authority")
    root = tmp_path / "authority"
    previous = os.getcwd()
    os.chdir(root)
    config = load_config()
    config.sync.serve = True
    save_config(config)
    _, invite = authority.device_keys.invite("laptop")
    authority.commit()

    from civex.server.app import create_app

    try:
        with serve(create_app()) as url:
            yield url, invite, authority
    finally:
        os.chdir(previous)


def test_a_project_seeds_the_authority_and_a_second_device_joins(project, server):
    url, invite, authority = server
    first = project("first")
    populate(first)
    assert first.sync_svc.connect(url, invite) == "seeded"
    first.commit()
    assert len(snapshots(authority)["record"]) == 4

    _, invite2 = authority.device_keys.invite("tablet")
    authority.commit()
    second = project("second")
    assert second.sync_svc.connect(url, invite2) == "joined"
    second.commit()
    assert snapshots(second)["record"] == snapshots(authority)["record"]
    # Joined once, a device signs in with its key from then on.
    second.sync_svc.sync()


def test_a_wrong_invite_is_a_clear_refusal(project, server):
    url, _, _ = server
    ctx = project("stranger")
    with pytest.raises(SyncError, match="invite") as e:
        ctx.sync_svc.connect(url, "civex_inv_not-one")
    assert not e.value.retryable


def test_a_different_server_at_the_address_is_refused_before_anything_is_sent(
    project, server, monkeypatch
):
    """The device keeps the key of the authority it joined; a server that can't
    sign with it (another machine at that address) gets nothing."""
    url, invite, authority = server
    first = project("first")
    populate(first)
    assert first.sync_svc.connect(url, invite) == "seeded"
    first.commit()
    real = DeviceKeys.start_session
    impostor = keys.new_private_key()

    def answer_as_another(self, device_id, at, signature):
        grant = real(self, device_id, at, signature)
        return replace(grant, signature=keys.sign(impostor, session_answer(signature)))

    monkeypatch.setattr(DeviceKeys, "start_session", answer_as_another)
    pushed = len(authority.sync_repo.entries_after(0, 1000)[0])
    first.record_svc.add("study", "encounter", {"site": "new", "depth": 9.0})
    first.commit()
    with pytest.raises(SyncError, match="not the one this computer joined") as e:
        first.sync_svc.sync()
    assert not e.value.retryable
    assert len(authority.sync_repo.entries_after(0, 1000)[0]) == pushed


def test_an_unreachable_authority_is_retryable(project):
    ctx = project("lonely")
    with pytest.raises(SyncError) as e:
        ctx.sync_svc.connect("http://127.0.0.1:9", "civex_inv_x")
    assert e.value.retryable


def test_the_library_over_a_socket(project, server):
    """Versions, a refusal (403, kept apart from a sign-in failure) and a
    removal (204, no body) through the real transport."""
    from civex.domain.exceptions import NotAllowedError
    from civex.domain.library import WORKFLOW

    url, invite, authority = server
    laptop = project("laptop")
    laptop.sync_svc.connect(url, invite)
    laptop.commit()
    text = "name: tidy\nsteps:\n  - id: a\n    plugin: civex.value_from_filename@1\n    config:\n      field: site\n"
    laptop.workflow_svc.save("tidy", text)

    with pytest.raises(NotAllowedError, match="may not publish"):
        laptop.library_svc.publish(WORKFLOW, "tidy")

    authority.device_keys.allow_publish("laptop", True)
    authority.commit()
    assert laptop.library_svc.publish(WORKFLOW, "tidy").items[0].version == 1
    laptop.workflow_svc.save("tidy", text.replace("site", "depth"))
    assert laptop.library_svc.publish(WORKFLOW, "tidy").items[0].version == 2

    first = laptop.library_svc.show(WORKFLOW, "tidy", version=1)
    assert first.content == text and first.local_version == 2
    laptop.library_svc.unpublish(WORKFLOW, "tidy", version=1)
    [left] = laptop.library_svc.browse()
    assert [h["version"] for h in left.history] == [2]


def test_a_workflows_files_install_back_through_the_real_routes(project, server):
    """A file's path has slashes (`steps/<workflow>/lib/x.jar`): the route must take them, or
    an install over the wire writes the workflow without a single one of its files."""
    from civex.domain.library import WORKFLOW

    url, invite, authority = server
    laptop = project("laptop")
    laptop.sync_svc.connect(url, invite)
    laptop.commit()
    authority.device_keys.allow_publish("laptop", True)
    config = (
        load_config()
    )  # the server's own settings (set_library would save the project's)
    config.sync.library = "all"
    save_config(config)
    authority.commit()
    folder = laptop.config.civex_dir / "steps" / "build"
    (folder / "lib").mkdir(parents=True)
    (folder / "run.sh").write_text("echo hi\n")
    (folder / "lib" / "data.txt").write_text("rows\n")
    laptop.workflow_svc.save(
        "build",
        "name: build\nsteps:\n  - id: a\n    run: sh run.sh\nsetup:\n  hub: {image: x}\n",
    )
    laptop.library_svc.publish(WORKFLOW, "build")
    (folder / "run.sh").unlink()
    (folder / "lib" / "data.txt").unlink()
    laptop.workflow_svc.delete("build", force=True)
    laptop.library_svc.install(WORKFLOW, "build", replace=True)
    assert (folder / "run.sh").read_text() == "echo hi\n"
    assert (folder / "lib" / "data.txt").read_text() == "rows\n"


def test_connect_and_pull_leave_no_open_sockets(project, server, monkeypatch):
    from civex.services.sync_transport import HttpSyncTransport

    made: list[HttpSyncTransport] = []
    real = HttpSyncTransport.__init__

    def init(self, *args, **kwargs):
        real(self, *args, **kwargs)
        made.append(self)

    monkeypatch.setattr(HttpSyncTransport, "__init__", init)
    url, invite, _ = server
    first = project("first")
    populate(first)
    first.sync_svc.connect(url, invite)
    first.commit()
    assert made
    sync_transport.close_shared()
    assert [t._wire.open_connections() for t in made] == [0] * len(made)
    made.clear()
    first.sync_svc.pull()
    first.sync_svc.identity()
    assert made
    sync_transport.close_shared()
    assert [t._wire.open_connections() for t in made] == [0] * len(made)


def test_a_delete_that_never_saw_an_edit_is_refused_over_the_wire(
    project, server, tmp_path, monkeypatch
):
    """Protocol 8: a record's delete carries the device's feed position
    (`base_seq`), not the record's values; over the real wire it still reaches
    the authority, which keeps the record another device edited since."""
    from civex.testing.convergence import live

    url, invite, authority = server
    first = project("first")
    populate(first)
    assert first.sync_svc.connect(url, invite) == "seeded"
    first.commit()
    _, invite2 = authority.device_keys.invite("tablet")
    authority.commit()
    # (another machine: two copies on one machine are one device to it)
    here = os.environ.get("CIVEX_USER_STATE")
    there = str(tmp_path / "tablet-state.toml")
    monkeypatch.setenv("CIVEX_USER_STATE", there)
    second = project("second")
    assert second.sync_svc.connect(url, invite2) == "joined"
    second.commit()

    def on(machine):
        if machine is None:
            monkeypatch.delenv("CIVEX_USER_STATE", raising=False)
        else:
            monkeypatch.setenv("CIVEX_USER_STATE", machine)

    target = live(second)[0]
    on(here)
    first.record_svc.update(str(target.id), {"site": "edited on first"})
    first.commit()
    first.sync_svc.sync()

    on(there)
    second.record_svc.delete(str(target.id))  # before pulling first's edit
    second.commit()
    sent = second.sync_repo.pending_entries(10)
    assert [e.action for e in sent] == ["delete"] and sent[0].base_seq is not None
    second.sync_svc.sync()
    assert {c.kind for c in second.sync_svc.conflicts()} == {"edit_vs_delete"}
    kept = authority.record_svc.get(str(target.id))
    assert kept.deleted_at is None and kept.data["site"] == "edited on first"
