"""`set_enabled_text` changes one line and keeps everything else."""

from __future__ import annotations

import pytest
import yaml

from civex.workflows.definition import WorkflowDef, set_enabled_text

_BASE = """\
# A comment people wrote
format: 2
name: >
  A folded
  name
steps: []  # none yet
"""


def _parsed(text: str) -> WorkflowDef:
    return WorkflowDef.model_validate(yaml.safe_load(text))


def test_a_file_without_the_key_is_on() -> None:
    assert _parsed(_BASE).enabled is True


def test_the_key_goes_before_name_and_comments_stay() -> None:
    off = set_enabled_text(_BASE, False)
    assert off == _BASE.replace("name: >", "enabled: false\nname: >")
    assert _parsed(off).enabled is False
    assert _parsed(off).name == "A folded name\n"


def test_an_existing_key_is_replaced_not_repeated() -> None:
    on = set_enabled_text(set_enabled_text(_BASE, False), True)
    assert on.count("enabled:") == 1
    assert _parsed(on).enabled is True


@pytest.mark.parametrize("asked", [True, False])
@pytest.mark.parametrize(
    "line",
    [
        '"enabled": {v}',
        "'enabled': {v}",
        'enabled: {v}\n"enabled": {v}',
        "? enabled\n: {v}",
    ],
)
def test_another_way_of_writing_the_key_is_switched_too(line: str, asked: bool) -> None:
    text = _BASE + line.replace("{v}", str(not asked).lower()) + "\n"
    changed = _parsed(set_enabled_text(text, asked))
    assert changed.enabled is asked
    assert changed.name == "A folded name\n"


def test_what_cannot_be_read_is_refused() -> None:
    for text in ("a: [", "- a list\n"):
        with pytest.raises(Exception):  # noqa: B017 - YAML's own error, or ours
            set_enabled_text(text, False)
