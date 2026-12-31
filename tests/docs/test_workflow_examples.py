"""Every whole workflow in the guides is one civex takes, and the example
library's scripts do what the guide says with what a run gives them."""

from __future__ import annotations

import csv
import re
import subprocess
import sys
from pathlib import Path

import pytest

from civex.services.ai.tools.builtins.workflow_tools import WORKFLOW_AUTHORING_GUIDE
from civex.workflows.contract_validation import validate_workflow
from civex.workflows.definition import parse_workflow

DOCS = Path(__file__).resolve().parents[2] / "docs"
LOANS = DOCS / "_screenshots" / "loans"
_YAML = re.compile(r"^( *)```yaml\n(.*?)^\1```", re.MULTILINE | re.DOTALL)


def _examples() -> dict[str, str]:
    found = {p.name: p.read_text("utf-8") for p in sorted(LOANS.glob("*.yaml"))}
    pages = {str(p.relative_to(DOCS)): p.read_text("utf-8") for p in DOCS.rglob("*.md")}
    for page, text in {**pages, "AI guide": WORKFLOW_AUTHORING_GUIDE}.items():
        for n, (_, block) in enumerate(_YAML.findall(text), 1):
            if re.search(r"^steps:", block, re.MULTILINE) and re.search(
                r"^name:", block, re.MULTILINE
            ):
                found[f"{page} {n}"] = block
    return found


EXAMPLES = _examples()


@pytest.mark.parametrize("name", EXAMPLES)
def test_an_example_workflow_is_valid(name: str) -> None:
    problems = validate_workflow(parse_workflow(EXAMPLES[name]), None)
    assert [str(p) for p in problems if p.level == "error"] == []


def _run(script: str, folder: Path, rows: list[dict[str, str]]) -> None:
    (folder / "in").mkdir()
    (folder / "out").mkdir()
    with (folder / "in/records.csv").open("w", newline="") as f:
        table = csv.DictWriter(f, list(rows[0]))
        table.writeheader()
        table.writerows(rows)
    subprocess.run([sys.executable, LOANS / "scripts" / script], cwd=folder, check=True)


LATE = [
    {"id": "1", "borrower": "Ana Ruiz", "due": "2020-01-02", "returned": ""},
    {"id": "2", "borrower": "Tom Becker", "due": "2999-01-02", "returned": ""},
    {"id": "3", "borrower": "Mei Lin", "due": "", "returned": "2020-01-02"},
]


def test_the_loan_check_warns_about_the_late_and_the_undated(tmp_path) -> None:
    _run("check_loan.py", tmp_path, LATE)
    assert (tmp_path / "out/warnings.txt").read_text().splitlines() == [
        "Ana Ruiz is overdue since 2020-01-02",
        "Mei Lin returned it, but it has no due date",
    ]


def test_the_report_lists_the_overdue_loans(tmp_path) -> None:
    _run("overdue.py", tmp_path, LATE)
    with (tmp_path / "out/overdue.csv").open() as f:
        assert list(csv.reader(f)) == [["Borrower", "Due"], ["Ana Ruiz", "2020-01-02"]]
