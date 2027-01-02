"""What a transfer that did not finish leaves behind, so the next try picks it
up where it stopped (`_civex/incoming/` in the project): the ticket of a big
upload to a bucket, and a download's bytes so far with the ranges that
arrived. Plain files, written whole and moved into place (a crash leaves the
old note or the new one, never half of one). Everything here is best effort:
a folder that cannot be written costs the resume, never the transfer."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from civex.domain.file_refs import checked_sha256

log = logging.getLogger(__name__)

# A note nobody picked up for this long is dropped (the server has given up on
# its upload by then, and a half-fetched file is as quick to fetch again).
STALE_SECONDS = 7 * 24 * 3600


class TransferNotes:
    def __init__(self, directory: Path) -> None:
        self._dir = directory
        self._lock = threading.Lock()
        self._swept = False

    # -- uploads: one note per file -----------------------------------------

    def upload_path(self, sha256: str) -> Path:
        return self._dir / f"{checked_sha256(sha256)}.upload.json"

    def upload(self, sha256: str, base: str, size: int) -> dict[str, Any] | None:
        """The note of an upload of this file to `base` that did not finish,
        or None (none, another server's, another size, unreadable)."""
        self._sweep()
        note = self._read(self.upload_path(sha256))
        if (
            note is None
            or note.get("base") != base
            or note.get("size") != size
            or not note.get("ticket")
        ):
            return None
        return note

    def keep_upload(self, sha256: str, base: str, size: int, ticket: str) -> None:
        self._write(
            self.upload_path(sha256), {"base": base, "size": size, "ticket": ticket}
        )

    def drop_upload(self, sha256: str) -> None:
        self._remove(self.upload_path(sha256))

    # -- downloads: the bytes so far and the ranges that arrived -------------

    def part_path(self, sha256: str) -> Path:
        return self._dir / f"{checked_sha256(sha256)}.part"

    def ranges_path(self, sha256: str) -> Path:
        return self._dir / f"{checked_sha256(sha256)}.part.json"

    def ranges(self, sha256: str, base: str, total: int, step: int) -> set[int] | None:
        """Where the ranges that arrived begin, of a download of this file
        from `base` cut in `step`s, when its bytes are still here at the right
        length; else None (start again)."""
        self._sweep()
        note = self._read(self.ranges_path(sha256))
        try:
            held = self.part_path(sha256).stat().st_size
        except OSError:
            return None
        if (
            note is None
            or note.get("base") != base
            or note.get("total") != total
            or note.get("step") != step
            or held != total
        ):
            return None
        return {int(n) for n in note.get("done", [])}

    def keep_ranges(
        self, sha256: str, base: str, total: int, step: int, done: set[int]
    ) -> None:
        self._write(
            self.ranges_path(sha256),
            {"base": base, "total": total, "step": step, "done": sorted(done)},
        )

    def drop_download(self, sha256: str) -> None:
        self._remove(self.part_path(sha256))
        self._remove(self.ranges_path(sha256))

    # -- plumbing -----------------------------------------------------------

    def left(self) -> list[str]:
        """The files with something kept here (for what a stop left behind)."""
        try:
            return sorted({n.split(".", 1)[0] for n in os.listdir(self._dir)})
        except OSError:
            return []

    def _read(self, path: Path) -> dict[str, Any] | None:
        try:
            note = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return None
        return note if isinstance(note, dict) else None

    def _write(self, path: Path, note: dict[str, Any]) -> None:
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            with self._lock:
                tmp.write_text(json.dumps(note), "utf-8")
                os.replace(tmp, path)
        except OSError as e:
            log.debug("could not keep %s: %s", path.name, e)

    def _remove(self, path: Path) -> None:
        try:
            path.unlink()
        except OSError:
            pass

    def _sweep(self) -> None:
        if self._swept:
            return
        self._swept = True
        cutoff = time.time() - STALE_SECONDS
        try:
            for entry in os.scandir(self._dir):
                try:
                    if entry.stat().st_mtime < cutoff:
                        os.unlink(entry.path)
                except OSError:
                    pass
        except OSError:
            pass
