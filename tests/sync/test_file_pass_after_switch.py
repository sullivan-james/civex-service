"""A file pass takes no sync lock, so a connect to another server can come in
while it is talking to the old one. Nothing the old server answered may be kept
after that: a file noted as "on the server" would never go to the new one."""

from __future__ import annotations

from civex.config import load_config_at
from civex.context import build_local_context
from civex.testing.peers import _use, build_study, connect, device


def _with_file(ctx, record, content: bytes) -> None:
    ctx.schema_svc.add_field("encounter", "scan", "file")
    ctx.commit()
    ref = ctx.file_svc.store_bytes(content, "scan.bin")
    ctx.record_svc.update(
        str(record.id), {"site": "x", "depth": 1.0, "scan": ref.to_dict()}
    )
    ctx.commit()


def _switch(laptop, project, monkeypatch):
    """Connect the laptop's project to a new server from another window."""
    monkeypatch.setenv(
        "CIVEX_USER_STATE", str(object.__getattribute__(laptop.sync_svc, "_state"))
    )
    other = build_local_context(load_config_at(laptop.config.project_root))
    replacement = project("replacement")
    _, invite = replacement.device_keys.invite("laptop")
    replacement.commit()
    other._holder = {}
    _use(other, replacement)
    other.sync_svc.connect("https://replacement.test", invite)
    other.commit()
    return other, replacement


def test_an_upload_to_the_old_server_is_not_kept_after_a_connect(
    project, authority, monkeypatch
):
    laptop = device(project, authority, "laptop")
    record = build_study(laptop)
    connect(laptop)
    _with_file(laptop, record, b"the scan")
    laptop.sync_svc.sync()

    transport = laptop._holder["inner"]
    real_upload = transport.upload_file
    switched: list = []

    def upload_then_switch(sha, source, size):
        real_upload(sha, source, size)  # the old server takes it...
        # ...and meanwhile the project is connected to another one.
        switched.append(_switch(laptop, project, monkeypatch))

    monkeypatch.setattr(transport, "upload_file", upload_then_switch)
    report = laptop.sync_svc.send_files()
    other, _ = switched[0]
    try:
        laptop.sync_repo.rollback()
        assert laptop.sync_repo.count_unconfirmed() == 1  # still to send
        assert report.stopped and report.sent == 0
        # So the next pass sends it to the new server.
        assert other.sync_repo.count_unconfirmed() == 1
    finally:
        other.close()


def test_a_probe_of_the_old_server_is_not_kept_after_a_connect(
    project, authority, monkeypatch
):
    laptop = device(project, authority, "laptop")
    record = build_study(laptop)
    connect(laptop)
    _with_file(laptop, record, b"the scan")
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()  # the old server holds it
    assert laptop.sync_repo.count_unconfirmed() == 0

    transport = laptop._holder["inner"]
    real_missing = transport.missing_files
    switched: list = []

    def missing_then_switch(shas):
        answer = real_missing(shas)  # "I hold it"
        if not switched:
            switched.append(_switch(laptop, project, monkeypatch))
        return answer

    monkeypatch.setattr(transport, "missing_files", missing_then_switch)
    report = laptop.sync_svc.send_files(everything=True)
    other, _ = switched[0]
    try:
        laptop.sync_repo.rollback()
        assert laptop.sync_repo.count_unconfirmed() == 1
        assert report.stopped
    finally:
        other.close()
