"""Writes docs/reference/standards.md from the crosswalk registry.

Run `uv run python docs/_gen/standards.py` after editing
`src/civex/domain/crosswalk/registry.yaml`; the page is committed, and
tests/domain/test_crosswalk.py fails when it differs from this output.
"""

from __future__ import annotations

from pathlib import Path

from civex.domain import crosswalk
from civex.domain.crosswalk.docs import PAGE, render

if __name__ == "__main__":
    out = Path(__file__).resolve().parents[2] / PAGE
    out.write_text(
        render(crosswalk.registry(), crosswalk.supported_standards()), encoding="utf-8"
    )
    print(f"wrote {out}")
