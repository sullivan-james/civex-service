"""The builder's tests use civex's steps as the server describes them."""

import json
from pathlib import Path

from civex.workflows.interface import described

FILE = Path(__file__).parents[2] / "frontend/src/test/step-infos.json"


def test_the_frontend_tests_know_the_steps_there_are() -> None:
    kept = json.loads(FILE.read_text(encoding="utf-8"))
    assert kept == json.loads(json.dumps(described())), f"write described() to {FILE}"
