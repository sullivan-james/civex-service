"""`may_change` for tests whose workflow writes: everything, in a collection."""

from __future__ import annotations

from typing import Any

from civex.workflows.may_change import OPS


def anything_in(*collections: str) -> list[dict[str, Any]]:
    return [{"collection": c, "can": list(OPS)} for c in collections]
