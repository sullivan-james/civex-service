"""`civex schema update-field --unit` keeps a field's UCUM code while the unit
stays the same (however spelled), and drops it when the unit changes."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from civex.config import load_config
from civex.context import build_local_context
from civex.main import app

runner = CliRunner()


def _rules(name: str) -> dict:
    ctx = build_local_context(load_config())
    try:
        (field,) = ctx.schema_svc.get("water").fields
        return dict(field.restrictions)
    finally:
        ctx.close()


def test_the_same_unit_keeps_its_code_and_another_drops_it(
    project_dir: Path,
) -> None:
    runner.invoke(app, ["schema", "create", "water"])
    result = runner.invoke(
        app,
        [
            "schema",
            "add-field",
            "water",
            "o2",
            "--type",
            "float",
            "--unit",
            "umol/kg",
            "--unit-code",
            "umol/kg",
        ],
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app, ["schema", "update-field", "water", "o2", "--unit", "umol/kg"]
    )
    assert result.exit_code == 0, result.output
    assert _rules("o2") == {"unit": "umol/kg", "unit_code": "umol/kg"}
    result = runner.invoke(
        app, ["schema", "update-field", "water", "o2", "--unit", "mg/l"]
    )
    assert result.exit_code == 0, result.output
    assert _rules("o2") == {"unit": "mg/l"}
