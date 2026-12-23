"""What a `uses:` step gets and gives: its `step.yaml`.

A step named by `uses:` is either one of civex's own (`civex/records`; its
`step.yaml` ships in `workflows/builtins/<name>/`) or a shared step of the
project (`./steps/<name>@sha256:<hash>`: the folder `steps/<name>/` of
`_civex/`, holding a `step.yaml` and whatever its command runs). A shared
step is pinned by the hash of its `step.yaml` (`domain.library.sha256_of`), so
a workflow never silently gets a step whose ports changed under it.

    name: Classify
    description: Votes on each selection.
    run: python3 classify.py in/selections.csv in/models out/votes.csv
    gets:
      - {name: selections, kind: table}
      - {name: models, kind: files, required: false}
    gives:
      - {name: votes, kind: table}

Built-ins and shared steps are read and checked the same way, by the same
model, and `contract_validation` checks a workflow against either alike.
"""

from __future__ import annotations

import re
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from civex.domain.library import SCRIPT_FOLDER, sha256_of
from civex.workflows.definition import Kind, check_line, check_name

BUILTIN_PREFIX = "civex/"
SHARED_PREFIX = f"./{SCRIPT_FOLDER}/"
STEP_FILE = "step.yaml"

_SHARED = re.compile(
    rf"^{re.escape(SHARED_PREFIX)}(?P<name>[A-Za-z0-9][A-Za-z0-9_-]{{0,99}})"
    r"(?:@sha256:(?P<pin>[0-9a-f]{64}))?$"
)


class InterfaceError(ValueError):
    """A `uses:` that names no step, or a step whose `step.yaml` is wrong or
    isn't the one pinned."""


class Slot(BaseModel):
    """One port a step gets or gives."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    kind: Kind
    required: bool = True
    description: str = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return check_name("port", v)


class StepInterface(BaseModel):
    """A `step.yaml`. `config`: the JSON Schema a step's `config:` is held
    to (none: it takes no config). `run`: a shared step's command line."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    description: str = ""
    run: str | None = None
    config: dict[str, Any] | None = None
    gets: tuple[Slot, ...] = ()
    gives: tuple[Slot, ...] = ()

    @field_validator("run")
    @classmethod
    def _run(cls, v: str | None) -> str | None:
        return None if v is None else check_line("`run`", v)

    @model_validator(mode="after")
    def _unique(self) -> "StepInterface":
        for side, slots in (("gets", self.gets), ("gives", self.gives)):
            names = [s.name for s in slots]
            if len(names) != len(set(names)):
                raise ValueError(f"`{side}` names a port twice")
        return self

    def slot(self, side: str, name: str) -> Slot | None:
        return next((s for s in getattr(self, side) if s.name == name), None)


def parse_interface(text: str, where: str) -> StepInterface:
    """The interface in a `step.yaml`'s text, or InterfaceError naming `where`."""
    from civex.workflows.definition import first_problem

    try:
        return StepInterface.model_validate(yaml.safe_load(text))
    except Exception as e:  # noqa: BLE001 - a bad step.yaml is one message
        raise InterfaceError(f"{where}: {first_problem(e)}") from e


@lru_cache(maxsize=None)
def builtin(name: str) -> StepInterface:
    """The interface of `civex/<name>` (a name `parse_uses` gave), or InterfaceError."""
    path = resources.files("civex.workflows.builtins") / name / STEP_FILE
    if not path.is_file():
        raise InterfaceError(f"'{BUILTIN_PREFIX}{name}' isn't one of civex's steps")
    return parse_interface(path.read_text(encoding="utf-8"), f"{BUILTIN_PREFIX}{name}")


def parse_uses(uses: str) -> tuple[str | None, str | None, str | None]:
    """`(builtin, shared, pin)` named by `uses`: `("records", None, None)` for
    `civex/records`, `(None, "x", "<hash>" or None)` for `./steps/x@sha256:...`;
    InterfaceError for anything else."""
    if uses.startswith(BUILTIN_PREFIX):
        name = uses[len(BUILTIN_PREFIX) :]
        if re.fullmatch(r"[a-z][a-z0-9_]*", name):
            return name, None, None
    m = _SHARED.match(uses)
    if m is not None:
        return None, m["name"], m["pin"]
    raise InterfaceError(
        f"'{uses}' names no step: use one of civex's ({BUILTIN_PREFIX}<name>) "
        f"or a shared one ({SHARED_PREFIX}<name>@sha256:<hash>)"
    )


def builtin_names() -> list[str]:
    """Every built-in step, as `uses:` names it."""
    root = resources.files("civex.workflows.builtins")
    return sorted(
        f"{BUILTIN_PREFIX}{p.name}"
        for p in root.iterdir()
        if p.is_dir() and (p / STEP_FILE).is_file()
    )


def described() -> list[dict[str, Any]]:
    """Every built-in step's contract as plain data (`id`, `name`, `description`,
    `config_schema`, `gets`, `gives`), for whoever offers them to a person."""
    out = []
    for uses in builtin_names():
        face = builtin(uses[len(BUILTIN_PREFIX) :]).model_dump()
        config = face.pop("config") or {"type": "object", "properties": {}}
        del face["run"]
        out.append({"id": uses, **face, "config_schema": config})
    return out


def shared_step_text(civex_dir: Path, name: str) -> str | None:
    """The text of the shared step `name`'s `step.yaml`; None when absent."""
    path = civex_dir / SCRIPT_FOLDER / name / STEP_FILE
    return path.read_text(encoding="utf-8") if path.is_file() else None


def interface_for(uses: str, civex_dir: Path | None) -> StepInterface:
    """The interface `uses` names: a built-in, or a shared step of the project
    whose `_civex/` folder is `civex_dir`, checked against its pin. Raises
    InterfaceError saying what is wrong (for an unpinned or changed shared
    step, with the hash to pin)."""
    known, name, pin = parse_uses(uses)
    if known is not None:
        return builtin(known)
    assert name is not None
    text = shared_step_text(civex_dir, name) if civex_dir is not None else None
    if text is None:
        raise InterfaceError(
            f"there is no shared step '{name}' (`{SCRIPT_FOLDER}/{name}/{STEP_FILE}`)"
        )
    actual = sha256_of(text)
    pinned = f"{SHARED_PREFIX}{name}@sha256:{actual}"
    if pin is None:
        raise InterfaceError(f"pin the shared step '{name}': `uses: {pinned}`")
    if pin != actual:
        raise InterfaceError(
            f"the shared step '{name}' changed since it was pinned: check what it "
            f"gets and gives, then pin it again: `uses: {pinned}`"
        )
    return parse_interface(text, f"{SCRIPT_FOLDER}/{name}/{STEP_FILE}")
