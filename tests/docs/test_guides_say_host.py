"""The guides are about civex, which a host (a service that serves many
projects) can run: they say "a host", never name one product's server."""

from __future__ import annotations

import re
from pathlib import Path

GUIDES = Path(__file__).resolve().parents[2] / "docs" / "guides"
# The releases guide names the release host by its product name.
NAMED = {"releases.md"}


def test_the_sync_guide_says_a_host_not_the_hub() -> None:
    text = (GUIDES / "sync.md").read_text()
    assert "(a host does)" in text
    assert not re.search(r"\bthe hub\b", text, re.IGNORECASE)


def test_no_other_guide_calls_a_host_the_hub() -> None:
    for page in GUIDES.glob("*.md"):
        if page.name in NAMED:
            continue
        assert not re.search(r"\(the hub\b", page.read_text(), re.IGNORECASE), page.name
