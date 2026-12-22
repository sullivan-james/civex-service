"""Generates docs/reference/plugins/<slug>.md for every built-in
step by splicing the tables of its `step.yaml` into the hand-written prose at
docs/_prose/plugins/<slug>.md. The per-plugin YAML examples and gotchas in
that prose can't be derived from it, so they're kept
hand-written rather than generated (tests/docs/test_plugin_prose_complete.py
is the drift check that a prose file exists for every built-in step)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import mkdocs_gen_files

from civex.workflows.interface import described

PROSE_DIR = Path("docs/_prose/plugins")
MARKER = "<!-- civex:tables -->"


def _cell(text: str) -> str:
    """Escape `|` so a description/type containing one (e.g. `output_type`'s
    "string | integer | ...") doesn't get parsed as extra table columns."""
    return text.replace("|", "\\|")


def ports_table(slots: list[dict[str, Any]], title: str) -> str:
    if not slots:
        return ""
    lines = [
        f"**{title}**\n",
        "| Name | Kind | Required | Description |",
        "|---|---|---|---|",
    ]
    for slot in slots:
        lines.append(
            f"| `{slot['name']}` | {slot['kind']} | "
            f"{'yes' if slot['required'] else 'no'} | {_cell(slot['description'])} |"
        )
    return "\n".join(lines) + "\n\n"


def _prop_type(prop: dict[str, Any]) -> str:
    if "type" in prop:
        return prop["type"]
    if "enum" in prop:
        return " | ".join(prop["enum"])
    return "any"


def _prop_default(prop: dict[str, Any]) -> str:
    if "default" not in prop:
        return ""
    default = prop["default"]
    if default is None:
        return "null"
    if default == "":
        return '""'
    return str(default)


def config_table(schema: dict) -> str:
    """The step's settings."""
    properties = schema.get("properties", {})
    if not properties:
        return ""
    required = set(schema.get("required", []))
    lines = [
        "**Config**\n",
        "| Field | Type | Required | Default | Description |",
        "|---|---|---|---|---|",
    ]
    for name, prop in properties.items():
        lines.append(
            f"| `{name}` | {_cell(_prop_type(prop))} | {'yes' if name in required else 'no'} "
            f"| {_cell(_prop_default(prop))} | {_cell(prop.get('description', ''))} |"
        )
    return "\n".join(lines) + "\n\n"


for step in described():
    slug = step["id"].removeprefix("civex/")  # one page per step
    prose = (PROSE_DIR / f"{slug}.md").read_text()
    tables = (
        ports_table(step["gets"], "Gets")
        + ports_table(step["gives"], "Gives")
        + config_table(step["config_schema"])
    )
    with mkdocs_gen_files.open(f"reference/plugins/{slug}.md", "w") as f:
        f.write(prose.replace(MARKER, tables))
