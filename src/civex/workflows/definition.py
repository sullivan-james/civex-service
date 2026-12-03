from __future__ import annotations

import copy
import re
from pathlib import Path

from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from civex.domain.exceptions import ValidationError as CivexValidationError
from civex.domain.filters import parse_filter_tree
from civex.workflows import upgrades
from civex.workflows.may_change import ChangeRule
from civex.workflows.schedule import parse_cron


#: The plugin id of a step that is a program (`StepDef.run`), run through a
#: `StepRunner` (`workflows.step_contract`) rather than a plugin.
RUN_STEP_PLUGIN = "civex.step"


def size_bytes(text: str) -> int:
    """ "512m" -> bytes (k, m, g; a bare number is bytes)."""
    unit = {"k": 1024, "m": 1024**2, "g": 1024**3}.get(text[-1], 1)
    return int(text[:-1] if text[-1] in "kmg" else text) * unit


#: Most records one run may hold: a longer list is split into several runs.
MAX_RUN_RECORDS = 10_000

_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@+-]*$")
#: Most characters one shell step's commands may hold.
MAX_COMMAND_CHARS = 64 * 1024


def check_image(v: str | None) -> str | None:
    """An image reference as written in a workflow, or ValueError."""
    if v is not None and not _IMAGE.match(v):
        raise ValueError(
            f"'{v}' isn't an image reference (no spaces, and it can't start with '-')"
        )
    return v


MULTI_LINE_RUN_MESSAGE = (
    "`run` is one command line. Put the commands in a file in the workflow's "
    "folder and run it, e.g. `Rscript analysis.R`"
)

REFUSED_PLUGIN_MESSAGE = (
    "custom plugins were removed; write this as a `run:` step "
    "(docs/guides/steps.md#from-a-plugin)"
)


#: What a `run:` step may say besides its command: the file fields it is given.
STEP_KEYS = {"command", "files"}

#: Where the settings a step or workflow once had went.
_MOVED = {
    "image": "the image goes in `setup: {hub: {image: ...}}`",
    "setup": "setup commands go in the workflow's `setup:` (`hub:` or `computer:`)",
    "env": "set variables in the command or a script",
    "cache": "setup is kept between runs by itself; there is no `cache`",
    "children": "`children` was removed",
    "for_each": "`for_each` was removed: loop in the script",
    "outputs": "`outputs` was removed: write results to $CIVEX_OUT",
    "params": "`params` was removed: give a script its options on its command line",
    "context": "`context` was removed",
    "lookup": "`lookup` was removed",
    "group_by": "`group_by` was removed",
    "continue-on-error": "`continue-on-error` was removed",
    "uses": "`uses:` was removed: run a script of the workflow's folder",
    "with": "`with:` was removed: give a script its options on its command line",
    "shell": "a step runs its command with bash",
    "file": "run the file: `run: bash steps.sh`",
    "working-directory": "`cd` in the command",
    "may_change": "it is `permissions: {data: [...]}`",
    "review": "it is `permissions: {review: true}`",
    "network": "it is `permissions: {network: {setup: [sites], steps: none | any | [sites]}}`",
    "secrets": "it is `permissions: {secrets: [...]}`",
    "runs_on": "a workflow runs wherever it can: the hub with a `setup.hub`, computers always",
}


def removed_key_message(key: str) -> str:
    """Why `key` is refused in a workflow's text: it was removed or moved."""
    hint = _MOVED.get(key)
    if hint is None:
        return f"'{key}' isn't a setting of a step"
    return f"'{key}' isn't a workflow setting any more: {hint}"


MAX_SETUP_LINES = 100


class StepRun(BaseModel):
    """A step that is one command line (`run: Rscript analysis.R`; pipes and
    `&&` are fine), run by a `StepRunner` with `bash -e` in the workspace, the
    workflow's own files, as the working directory. Code lives in files of the
    workflow's folder, never in the workflow itself. stdout and stderr go to
    the log; the step passes when the command exits 0. What it changes it says
    with the `civex` command or files in `$CIVEX_OUT` (`workflows.step_cli`).

    `image` and `setup` are never written in a step: they are the workflow's
    `setup.hub`, filled in by `effective_run` for whatever runs the step."""

    command: str
    # Which file fields are staged for the step: only these (default: all of
    # them). Name them, so a step that needs one audio field is not given every
    # large file on the record.
    files: list[str] | None = None
    image: str | None = None
    setup: list[str] = []

    model_config = ConfigDict(populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _refuse_removed_kinds(cls, data: Any) -> Any:
        if isinstance(data, dict) and ("script" in data or "cmd" in data):
            raise ValueError(REFUSED_PLUGIN_MESSAGE)
        return data

    @field_validator("command")
    @classmethod
    def _command(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("`run` has no commands in it")
        if "\n" in v.strip() or "\r" in v.strip():
            raise ValueError(MULTI_LINE_RUN_MESSAGE)
        if "\0" in v or len(v) > MAX_COMMAND_CHARS:
            raise ValueError(
                f"`run` holds a NUL or is over {MAX_COMMAND_CHARS // 1024} KB of text"
            )
        return v

    def setup_hash(self) -> str | None:
        """What names the image built by `setup`: a hash of the base image and
        the lines; None when there is no setup (the image runs as it is)."""
        if not self.setup:
            return None
        import hashlib
        import json

        data = json.dumps([self.image, self.setup], separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()


class StepDef(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    # What the step is called on screen; `id` stays what other steps name it by.
    name: str | None = None
    plugin: str = RUN_STEP_PLUGIN
    # Set: the step is a program (see StepRun), not a plugin.
    run: StepRun | None = None
    config: dict = {}
    inputs: dict[str, str] = {}  # input_name → "step_id.output_name"
    # Wall-clock budget in seconds for this step; overrides
    # [workflows].step_timeout from config.toml when set.
    timeout: int | None = None
    # Restricted boolean expression (see workflows/conditions.py) gating
    # whether the executor dispatches this step at all. "if" is a Python
    # keyword, hence the alias.
    if_: str | None = Field(default=None, alias="if")

    @model_validator(mode="before")
    @classmethod
    def _shell_form(cls, data: Any) -> Any:
        """`run: <command>`: the step's own other keys (`files`) go into its
        `run:` block; a key that was removed or moved is refused, saying where
        it went."""
        if not isinstance(data, dict):
            return data
        if "uses" in data:
            raise ValueError(f"step '{data.get('id')}': {removed_key_message('uses')}")
        if "run" in data and data["run"] is None:
            # A dumped built-in step (`model_dump` writes `run: None`).
            data = {k: v for k, v in data.items() if k != "run"}
        if (
            isinstance(data.get("run"), dict)
            and set(data["run"]) <= set(StepRun.model_fields)
            and not data["run"].get("image")
            and not data["run"].get("setup")
        ):
            # A dumped `run:` step: already the block this validator makes,
            # so a dump validates again (a save that edits the model).
            return data
        if "run" in data and not isinstance(data["run"], str):
            raise ValueError(f"step '{data.get('id')}': `run` is one command line")
        if "run" not in data:
            return data
        own = {
            "id",
            "name",
            "plugin",
            "run",
            "config",
            "inputs",
            "timeout",
            "if",
        }
        data = dict(data)
        block: dict[str, Any] = {}
        if "run" in data:
            block["command"] = data.pop("run")
        for key in list(data):
            if key not in own:
                block[key] = data.pop(key)
        unknown = sorted(set(block) - STEP_KEYS)
        if unknown:
            raise ValueError(
                f"step '{data.get('id')}': {removed_key_message(unknown[0])}"
            )
        data["run"] = block
        return data

    @model_validator(mode="after")
    def _run_or_plugin(self) -> "StepDef":
        if (self.run is not None) != (self.plugin == RUN_STEP_PLUGIN):
            raise ValueError(
                f"step '{self.id}': give either `plugin` or `run`, not both or neither"
            )
        return self


class RecordEventTrigger(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    schema_name: str = Field(alias="schema")
    fields: list[str] | None = (
        None  # record_updated only: trigger only if one of these fields changed
    )


class ScheduleTrigger(BaseModel):
    """Starts the workflow on a clock, in UTC (`workflows.schedule`). Only a
    host that runs workflows for a project acts on it: it ticks and starts
    the run. A computer never does."""

    cron: str
    # The records a fired run is about: those of this kind (and matching
    # `where`, a filter tree), at most `limit`. Without `schema` the run is
    # about no record. One run holds them all when the workflow is `batch`,
    # else there is one run each. With `schema` and nothing matching, nothing runs.
    schema_name: str | None = Field(default=None, alias="schema")
    where: dict | None = None
    limit: int = Field(default=1000, ge=1, le=10_000)

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("cron")
    @classmethod
    def _cron(cls, v: str) -> str:
        parse_cron(v)  # ValueError becomes a validation error
        return v


class WorkflowFinishedTrigger(BaseModel):
    """Starts the workflow when another one (`workflow`, by name) finishes:
    `when: succeeded` (the default) after it ends without failing, `finished`
    after it ends either way. A stopped run starts nothing. The follower runs
    on the finished run's records: for `succeeded` only those that did not
    fail, for `finished` all of them; a run about no record starts a follower
    about no record, and only one that has no kind of record.

    Where a run ends, the followers start: on a computer civex starts them
    itself. A host starts the followers of the runs it runs itself: with
    the parent's records (minus the failed ones for `succeeded`), held to
    `triggers.where` (`civex.workflows.host.passing`), and never a workflow
    already in the chain of runs that led to it (no repeats)."""

    workflow: str = Field(min_length=1)
    when: Literal["succeeded", "finished"] = "succeeded"


class Triggers(BaseModel):
    record_created: RecordEventTrigger | None = None
    record_updated: RecordEventTrigger | None = None
    schedule: ScheduleTrigger | None = None
    workflow_finished: WorkflowFinishedTrigger | None = None
    # Only records matching this filter tree (`civex.domain.filters` wire
    # shape, as a schedule's `where`) start it by itself: every automatic
    # start (a record added or changed, a schedule, another workflow
    # finishing) is held to it. A run started by hand is not.
    where: dict | None = None

    @field_validator("where")
    @classmethod
    def _where(cls, v: dict | None) -> dict | None:
        if v is not None:
            try:
                parse_filter_tree(v)
            except CivexValidationError as e:
                raise ValueError(f"triggers.where: {e}") from e
        return v


class WorkflowInput(BaseModel):
    """Declares a named input that can be supplied when running a workflow manually.

    type: "files"  → list of FileRef dicts (resolved from paths/globs by the caller)
          "value"  → arbitrary scalar passed through as-is
    """

    type: str  # "files" | "value"
    label: str | None = None
    description: str | None = None
    # A `value` input nobody gave takes this (a threshold the workflow is set up
    # with, changed per run); a step reads it as `inputs: {x: __input__.name}`.
    default: Any = None


class Resources(BaseModel):
    """Caps a run asks for. `timeout` (seconds) is enforced by civex wherever
    it runs steps; `cpu` (cores) and `memory` (e.g. "512m", "2g") are for a
    host that confines a run, and ignored by a device."""

    cpu: float | None = Field(default=None, gt=0)
    memory: str | None = Field(default=None, pattern=r"^[1-9][0-9]*[kmg]?$")
    timeout: int | None = Field(default=None, gt=0)
    # Most disk a run's work folder (files staged in, files written out) may
    # hold, e.g. "5g": a run that goes over fails.
    scratch: str | None = Field(default=None, pattern=r"^[1-9][0-9]*[kmg]?$")


class Needs(BaseModel):
    """What the workflow declares it needs, so whoever runs it can grant
    exactly that and refuse the rest.

    `capabilities`: when given, the most any of its plugins may ask of the data
    (`read`, `write_records`, ...); civex refuses a workflow whose plugin asks
    for more. Left out, nothing is checked. What a run is allowed beyond
    that is in the workflow's `permissions:`."""

    capabilities: list[str] | None = None
    #: What each step may use where it runs (a host enforces all of it; the
    #: time limit holds everywhere).
    resources: Resources = Resources()


def _setup_lines(v: Any) -> Any:
    if isinstance(v, str):
        raise ValueError("`commands` is a list of commands, one per line")
    return v


def _one_line_each(v: list[str]) -> list[str]:
    if len(v) > MAX_SETUP_LINES:
        raise ValueError(f"at most {MAX_SETUP_LINES} setup commands")
    for line in v:
        if not line.strip():
            raise ValueError("a setup command is empty")
        if "\n" in line.strip() or "\r" in line.strip():
            raise ValueError(
                "a setup command is one line: give each command its own entry"
            )
        if "\0" in line or len(line) > MAX_COMMAND_CHARS:
            raise ValueError("a setup command is too long")
    return v


class HubSetup(BaseModel):
    """How a host prepares for the workflow's `run:` steps: an `image` (pinned
    by digest when saved on a host) and `commands`, run in order on top of it,
    each one line run with bash, with the workflow's folder there (as the
    working directory). Each line's result is kept, so a change builds again
    from the first line that changed."""

    model_config = ConfigDict(extra="forbid")

    image: str
    commands: list[str] = []

    @field_validator("image")
    @classmethod
    def _image_ref(cls, v: str) -> str:
        checked = check_image(v)
        if not checked:
            raise ValueError("`setup.hub.image` names an image")
        return checked

    _lines = field_validator("commands", mode="before")(_setup_lines)
    _each = field_validator("commands")(_one_line_each)


class ComputerSetup(BaseModel):
    """How a computer prepares for the workflow's `run:` steps: `commands` run
    in order, each one line run with bash, that install into the workflow's own
    folder of tools (never the system)."""

    model_config = ConfigDict(extra="forbid")

    commands: list[str] = []

    _lines = field_validator("commands", mode="before")(_setup_lines)
    _each = field_validator("commands")(_one_line_each)


#: A site a workflow may reach: a host name (`example.com`), every name under
#: one (`*.example.com`), either with an optional port (`example.com:8443`).
_SITE = re.compile(
    r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}(:\d{1,5})?$"
)
MAX_SITES = 50
#: A secret's name: what the step sees it as, an environment variable.
SECRET_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
#: The most characters a secret's value holds.
MAX_SECRET_CHARS = 16 * 1024


def _sites(v: Any) -> list[str]:
    """Site names, cleaned: lower case, a pasted `https://` and trailing slash
    dropped, each once. Anything else (a path, an address, a bare `*`) is
    refused with what a site looks like."""
    if v is None:
        return []
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        raise ValueError("sites are a list, like [example.com]")
    out: list[str] = []
    for raw in v:
        site = re.sub(r"^[a-z]+://", "", str(raw).strip().lower()).rstrip("/")
        if "/" in site:
            raise ValueError(f"{raw!r}: give the site's name only, like example.com")
        if not _SITE.match(site):
            raise ValueError(
                f"{raw!r} is not a site name: use one like example.com or *.example.com"
            )
        if site not in out:
            out.append(site)
    if len(out) > MAX_SITES:
        raise ValueError(f"at most {MAX_SITES} sites")
    return out


class Network(BaseModel):
    """What a workflow's runs may reach on the internet. `setup`: sites its
    setup may reach besides the package sites a host always allows there.
    `steps`: `none`, `any` site, or only the sites listed. The old single
    words still read: `none` and `setup` (no internet for the steps), `full`
    (any site)."""

    model_config = ConfigDict(extra="forbid")

    setup: list[str] = []
    steps: Literal["none", "any"] | list[str] = "none"

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, v: Any) -> Any:
        if v is None:
            return {}
        if isinstance(v, str):
            if v in ("none", "setup"):
                return {}
            if v == "full":
                return {"steps": "any"}
            raise ValueError(
                f"{v!r}: network is none, full, or {{setup: [sites], steps: none | any | [sites]}}"
            )
        return v

    @field_validator("setup", mode="before")
    @classmethod
    def _setup_sites(cls, v: Any) -> list[str]:
        return _sites(v)

    @field_validator("steps", mode="before")
    @classmethod
    def _step_sites(cls, v: Any) -> Any:
        if v in (None, "none", "any"):
            return v or "none"
        if isinstance(v, str) and v in ("full", "*"):
            return "any"
        sites = _sites(v)
        return sites or "none"

    @property
    def is_none(self) -> bool:
        return not self.setup and self.steps == "none"


class Permissions(BaseModel):
    """What a workflow's runs are allowed, in one place, shared by every place
    it runs. `data`: what its runs change (`workflows.may_change`); None (left
    out): built-in steps save what their settings name, code nothing; empty:
    nothing. `review`: hold what a run would save until someone approves it.
    `network`: what its setup and steps may reach (`Network`); a host always
    lets setup reach its package sites. `secrets`: names of
    values a hub gives its steps (a computer has none). `computer`: on a
    computer, the steps see only the workflow's own folder (`own_folder`) or
    `everything` (always so on Windows)."""

    model_config = ConfigDict(extra="forbid")

    data: list[ChangeRule] | None = None
    review: bool = False
    network: Network = Network()
    secrets: list[str] = []
    computer: Literal["own_folder", "everything"] = "own_folder"

    @field_validator("secrets")
    @classmethod
    def _secret_names(cls, v: list[str]) -> list[str]:
        for name in v:
            if not SECRET_NAME.match(name):
                raise ValueError(
                    f"{name!r}: a secret's name is capital letters, digits and"
                    " underscores, starting with a letter (like API_KEY)"
                )
        return list(dict.fromkeys(v))


class Setup(BaseModel):
    """Per place, in the same version: what is prepared before the steps run.
    A place with none uses its own tools."""

    model_config = ConfigDict(extra="forbid")

    hub: HubSetup | None = None
    computer: ComputerSetup | None = None


class WorkflowDef(BaseModel):
    name: str
    description: str | None = None
    # Whether its triggers start runs. Off, it runs only when someone starts
    # it (or tries it): a new workflow is made off, so its first run on real
    # data is one someone chose, after trying it. A file without the key is
    # on, as every workflow was before the key existed.
    enabled: bool = True
    # A trigger that matches many records at once (a push, an import, a bulk
    # edit) starts one run holding all of them, not one run per record.
    batch: bool = False
    needs: Needs = Needs()
    # How each place prepares for its `run:` steps (`Setup`).
    setup: Setup | None = None
    triggers: Triggers | None = None
    record_schema: str | None = (
        None  # schema the anchor record must have; enforced on manual runs
    )
    inputs: dict[str, WorkflowInput] | None = None
    # What its runs are allowed (`Permissions`).
    permissions: Permissions = Permissions()
    steps: list[StepDef]

    @model_validator(mode="before")
    @classmethod
    def _no_apply_steps(cls, v: Any) -> Any:
        """A run saves when it ends: an Apply step (`civex.apply@1`) written by
        an older editor is dropped."""
        if isinstance(v, dict) and isinstance(v.get("steps"), list):
            steps = [
                s
                for s in v["steps"]
                if not (
                    isinstance(s, dict)
                    and str(s.get("plugin") or s.get("uses") or "").startswith(
                        "civex.apply"
                    )
                )
            ]
            if len(steps) != len(v["steps"]):
                v = {**v, "steps": steps}
        return v

    @model_validator(mode="before")
    @classmethod
    def _refuse_removed(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        for key in (
            "image",
            "env",
            "cache",
            "children",
            "may_change",
            "review",
            "runs_on",
        ):
            if key in data:
                raise ValueError(removed_key_message(key))
        needs = data.get("needs")
        for key in ("network", "secrets"):
            if isinstance(needs, dict) and key in needs:
                raise ValueError(removed_key_message(key))
        return data

    @property
    def resources(self) -> Resources:
        """What each step may use (`needs.resources`)."""
        return self.needs.resources

    @property
    def step_network(self) -> str | list[str]:
        """What a step may reach: "full" (any site), "none", or only these
        sites (a list of site names)."""
        steps = self.permissions.network.steps
        return "full" if steps == "any" else steps

    @property
    def setup_sites(self) -> list[str]:
        """Sites the setup may reach besides a host's package sites."""
        return list(self.permissions.network.setup)

    @property
    def hub_setup(self) -> HubSetup | None:
        return self.setup.hub if self.setup else None

    @property
    def places(self) -> list[str]:
        """Where this version can run: `hub` (it has no commands, or has a hub
        setup) and `computers` (always: a computer uses its own tools)."""
        commands = any(s.run is not None for s in self.steps)
        return (["hub"] if not commands or self.hub_setup else []) + ["computers"]

    @model_validator(mode="after")
    def _consistent(self) -> "WorkflowDef":
        t = self.triggers
        if self.batch and (
            t is None
            or not (t.record_created or t.record_updated or t.workflow_finished)
        ):
            raise ValueError(
                "`batch: true` groups the records a record_created, "
                "record_updated or workflow_finished trigger starts it on, and "
                "this workflow has none"
            )
        if t is not None and t.workflow_finished is not None:
            if t.workflow_finished.workflow == self.name:
                raise ValueError(
                    "`workflow_finished` names this workflow itself: it can't "
                    "start when it finishes"
                )
        if t is not None and t.where is not None and record_kind(self) is None:
            raise ValueError(
                "`triggers.where` needs a kind of record (`record_schema`) to filter"
            )
        if self.permissions.secrets and "hub" not in self.places:
            raise ValueError(
                "secrets are given only on the hub, and this workflow has no hub setup"
            )
        return self


def record_kind(wf: WorkflowDef) -> str | None:
    """The kind of record the workflow works on: its `record_schema`, else the
    kind one of its triggers names; None when it has none."""
    t = wf.triggers
    if wf.record_schema:
        return wf.record_schema
    if t is None:
        return None
    for trig in (t.record_created, t.record_updated, t.schedule):
        if trig is not None and trig.schema_name:
            return trig.schema_name
    return None


def can_run_in(wf: WorkflowDef, place: str) -> bool:
    """Whether `wf` runs in `place` ("server": a host; "device": a computer).
    One workflow runs in both: a host runs whatever has no commands or has a
    hub setup; a computer runs every workflow with its own tools."""
    if place == "server":
        return "hub" in wf.places
    return "computers" in wf.places


def effective_run(wf: WorkflowDef, spec: StepRun) -> StepRun:
    """The step's `run:` as it is run on a host: in the workflow's hub setup
    (its image and commands). The one place a host and the executor read these
    from."""
    hub = wf.hub_setup
    if hub is None:
        return spec
    return spec.model_copy(update={"image": hub.image, "setup": list(hub.commands)})


def run_inputs(wf: WorkflowDef) -> dict[str, WorkflowInput]:
    """What a person is asked for when starting the workflow: the Files steps
    set to be chosen at run time (named by their step id, whose files they
    become), then any plain `inputs` the workflow declares."""
    asked: dict[str, WorkflowInput] = {}
    for step in wf.steps:
        if upgrades.split_step(step.plugin)[0] != "civex.files":
            continue
        if step.config.get("source", "run") != "run":
            continue
        asked[step.id] = WorkflowInput(
            type="files", label=step.config.get("label") or step.id
        )
    return {**asked, **(wf.inputs or {})}


#: The most text one value given at start may hold.
MAX_VALUE_TEXT = 10_000


def given_values(wf: WorkflowDef, raw: dict[str, Any] | None) -> dict[str, Any]:
    """The `value` inputs a person gave when starting `wf`, checked: each one
    declared, a number, yes/no or text. A blank is "not given", so the input's
    `default` stands. Raises ValueError naming what is wrong."""
    asked = {k for k, v in (wf.inputs or {}).items() if v.type == "value"}
    out: dict[str, Any] = {}
    for name, value in (raw or {}).items():
        if name not in asked:
            raise ValueError(f"'{name}' isn't a value this workflow asks for.")
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        if not isinstance(value, (bool, int, float, str)):
            raise ValueError(f"'{name}' must be a number, yes/no or text.")
        if isinstance(value, str) and len(value) > MAX_VALUE_TEXT:
            raise ValueError(f"'{name}' is too long.")
        out[name] = value
    return out


def trigger_summaries(wf: WorkflowDef) -> list[str]:
    """What starts a workflow by itself, one line per trigger ("record_created
    on sample (site, depth)"): what the list and the library show."""
    out = []
    if wf.triggers is not None and wf.triggers.schedule is not None:
        out.append(f"schedule {wf.triggers.schedule.cron}")
    for event in ("record_created", "record_updated"):
        trigger = getattr(wf.triggers, event, None) if wf.triggers else None
        if trigger is None:
            continue
        text = f"{event} on {trigger.schema_name}"
        if trigger.fields:
            text += f" ({', '.join(trigger.fields)})"
        out.append(text)
    after = wf.triggers.workflow_finished if wf.triggers else None
    if after is not None:
        verb = "succeeds" if after.when == "succeeded" else "finishes"
        out.append(f"after {after.workflow} {verb}")
    return out


def strip_enabled_text(content: str) -> str:
    """`content` without its top-level `enabled:` line: a workflow's text as
    published, whether the person here has it on or off."""
    return re.sub(r"(?m)^enabled\s*:.*\n?", "", content)


def set_enabled_text(content: str, enabled: bool) -> str:
    """`content` with its top-level `enabled:` set, every other line (and so
    every comment) as it was: the one way a workflow is switched on or off, so
    a hand-written file keeps its layout. The key goes just before `name:` when
    the file has none."""
    value = "true" if enabled else "false"
    lines = content.splitlines(keepends=True)
    key = re.compile(r"^enabled\s*:")
    for i, line in enumerate(lines):
        if key.match(line):
            lines[i] = f"enabled: {value}\n"
            return "".join(lines)
    # Just before `name:`, which every workflow has at the top level: a key
    # put before another top-level key is valid whatever follows `name:`
    # (a folded block, a comment).
    at = next((i for i, line in enumerate(lines) if re.match(r"^name\s*:", line)), 0)
    lines.insert(at, f"enabled: {value}\n")
    return "".join(lines)


def parse_workflow(text: str) -> WorkflowDef:
    """A workflow from its YAML text, upgraded in memory to this civex's steps
    first (`workflows.upgrades`), nothing written. Raises `NeedsNewerCivex` for
    a step version this civex doesn't have, `WorkflowUpgradeError` for an old
    workflow that can't be upgraded by itself."""
    raw = yaml.safe_load(text)
    if isinstance(raw, dict):
        raw = copy.deepcopy(raw)
        upgrades.upgrade_raw(raw)
    return WorkflowDef.model_validate(raw)


def first_problem(e: BaseException) -> str:
    """The first thing wrong with a workflow that can't be read, in one line:
    what a list shows beside it ("'image' isn't a workflow setting any more:
    ..."), where `e` is what `parse_workflow` or `load_workflow` raised."""
    from pydantic import ValidationError as PydanticError

    if isinstance(e, PydanticError) and e.errors():
        err = e.errors()[0]
        msg = str(err.get("msg") or "")
        for prefix in ("Value error, ", "Assertion failed, "):
            if msg.startswith(prefix):
                msg = msg[len(prefix) :]
        where = ".".join(str(x) for x in err.get("loc") or ())
        return f"{where}: {msg}" if where and err.get("type") != "value_error" else msg
    text = str(e).strip() or type(e).__name__
    return text.splitlines()[0]


def name_in_text(text: str, default: str) -> str:
    """The `name:` a workflow's text gives, read without checking the rest
    (for one that can't be read as a whole), else `default`."""
    try:
        raw = yaml.safe_load(text)
    except Exception:
        return default
    name = raw.get("name") if isinstance(raw, dict) else None
    return name.strip() if isinstance(name, str) and name.strip() else default


def load_workflow(path: Path) -> WorkflowDef:
    """The workflow in a file. A file written for older steps is upgraded and
    rewritten here (its old text kept as `<name>.yaml.bak`): see
    `workflows.upgrades`."""
    raw, _ = upgrades.upgrade_file(path, path.read_text(encoding="utf-8"))
    return WorkflowDef.model_validate(raw)
