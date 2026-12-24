"""What a refused command says is what was typed, brackets included."""

import pytest
import typer

from civex.cli.utils import fail


@pytest.mark.parametrize("name", ["[abc]d", "[/x]", "/data/[old]/x"])
def test_a_refusal_says_brackets_as_they_are(name, capsys):
    with pytest.raises(typer.Exit):
        fail(f"No active device named {name}.")
    assert f"No active device named {name}." in capsys.readouterr().out
