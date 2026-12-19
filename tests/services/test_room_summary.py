"""Room for new files over every drive a write may use: connected drives
measured, offline ones by what their allocation leaves, or unknown."""

from __future__ import annotations

from pathlib import Path

import pytest

from civex.context import AppContext


def test_room_connected_and_offline(
    ctx: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, gb in (("a", None), ("b", 1.0), ("c", None)):
        (tmp_path / name).mkdir()
        ctx.store_svc.add_volume(name, str(tmp_path / name), allocated_gb=gb)
    ctx.store_svc.set_queue(["a", "b", "c"])
    store = ctx.file_svc._store
    monkeypatch.setattr(store, "room_on", lambda volume: 500 if volume == "a" else None)

    room = ctx.file_svc.room()

    assert room is not None
    assert room.connected_bytes == 500
    assert room.offline_bytes == 1024**3
    assert room.with_offline_bytes == 500 + 1024**3
    assert room.offline == ["b", "c"]
    assert room.offline_unknown == ["c"]


def test_a_copy_into_the_store_can_be_stopped(ctx: AppContext, tmp_path: Path) -> None:
    from civex.domain.exceptions import CopyStopped

    src = tmp_path / "big.bin"
    src.write_bytes(b"x" * (3 * 1024 * 1024))
    asked = []

    def stop() -> bool:
        asked.append(1)
        return len(asked) > 1  # after the first chunk

    with pytest.raises(CopyStopped):
        ctx.file_svc.store(src, stop=stop)
    ref = ctx.file_svc.store(src)
    assert ctx.file_svc.exists(ref.sha256)
    scratch = [p for p in (ctx.config.project_root).rglob("*") if "tmp" in p.name]
    assert all(p.stat().st_size != 1024 * 1024 for p in scratch if p.is_file())
