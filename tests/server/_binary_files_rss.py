"""Run in a subprocess: upload `megabytes` MB to a host library and print the peak
memory growth, so what an earlier test used does not hide it."""

from __future__ import annotations

import asyncio
import dataclasses
import resource
import sys
from pathlib import Path

from civex.config import load_config_at
from civex.context import build_context
from civex.domain import features as f
from civex.project import Project


def peak_kb() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak // 1024 if sys.platform == "darwin" else peak  # (bytes on macOS)


async def chunks(megabytes: int):
    block = b"\x00" + bytes(range(1, 256)) * 4112  # about 1 MB, with a NUL: not text
    for _ in range(megabytes):
        yield block
        await asyncio.sleep(0)


async def main(project_dir: Path, megabytes: int) -> None:
    config = load_config_at(project_dir)
    config.workflows.max_file_mb = megabytes + 50
    config.workflows.max_files_mb = megabytes + 50
    project = dataclasses.replace(
        Project.local(config), features=frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS})
    )
    ctx = build_context(project)
    try:
        before = peak_kb()
        saved = await ctx.library_svc.put_file("steps/big/model.bin", chunks(megabytes))
        ctx.commit()
        after = peak_kb()
    finally:
        ctx.close()
    print(f"size={saved.size} binary={saved.binary} grew_kb={after - before}")


asyncio.run(main(Path(sys.argv[1]), int(sys.argv[2])))
