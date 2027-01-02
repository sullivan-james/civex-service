"""A workflow file, format 2 (`workflows.upgrades` checks the format).

A workflow is one list of `steps`, run top to bottom. Data flows only down, as
named ports of three kinds: a Table, some Files or a Value. A step gets ports
given above it and gives ports of its own; port names are unique in a
workflow, and the workflow's `inputs` are ports given before the first step.
A step is either `uses:` (a built-in, `civex/records`, or a shared step of the
project, `./steps/<name>@sha256:<hash>`, whose `step.yaml` says what it gets
and gives: `workflows.interface`) or `run:` (one shell command line). Whether
the ports fit together is checked by `workflows.contract_validation`.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path

from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from civex.domain.exceptions import ValidationError as CivexValidationError
from civex.domain.filters import parse_filter_tree
from civex.workflows import upgrades
from civex.workflows.schedule import parse_cron


def size_bytes(text: str) -> int:
    """ "512m" -> bytes (k, m, g; a bare number is bytes)."""
    unit = {"k": 1024, "m": 1024**2, "g": 1024**3}.get(text[-1], 1)
    return int(text[:-1] if text[-1] in "kmg" else text) * unit


#: Most records one run may hold: a longer list is split into several runs.
MAX_RUN_RECORDS = 10_000

_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@+-]*$")
#: Most characters one command line may hold.
MAX_COMMAND_CHARS = 64 * 1024
#: Most lines the environment may hold.
MAX_LAYERS = 100

#: What a port is: a table (CSV and its column types), a folder of files, or
#: one value (a line of text, a number or a date).
Kind = Literal["table", "files", "value"]
KINDS: tuple[str, ...] = ("table", "files", "value")

#: A port's or a step's name: it names files (`in/<name>.csv`), so plain.
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


def check_name(what: str, v: str) -> str:
    if not _NAME.match(v):
        raise ValueError(
            f"{what} '{v}': letters, digits, '-' and '_', starting with a letter"
        )
    return v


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


def check_line(what: str, v: str) -> str:
    """`v` as one command line, or ValueError naming `what`."""
    if not v.strip():
        raise ValueError(f"{what} is empty")
    if "\n" in v.strip() or "\r" in v.strip():
        raise ValueError(MULTI_LINE_RUN_MESSAGE)
    if "\0" in v or len(v) > MAX_COMMAND_CHARS:
        raise ValueError(
            f"{what} holds a NUL or is over {MAX_COMMAND_CHARS // 1024} KB of text"
        )
    return v


#: Where `split: row` stops: the most chunks one step is cut into.
MAX_CHUNKS = 1_000


class SplitRows(BaseModel):
    """`split: {rows: N}`: the step's table cut into chunks of N rows."""

    model_config = ConfigDict(extra="forbid")

    rows: int = Field(ge=1)


Split = Literal["row"] | SplitRows


def chunk_count(split: Split, rows: int) -> int:
    """How many tasks a step split by `split` runs for a table of `rows` rows,
    or ValueError past `MAX_CHUNKS`."""
    size = 1 if split == "row" else split.rows  # type: ignore[union-attr]
    count = -(-rows // size)
    if count > MAX_CHUNKS:
        raise ValueError(
            f"this would cut the table into {count} chunks; the most is "
            f"{MAX_CHUNKS}: split it into more rows per chunk"
        )
    return count


class Port(BaseModel):
    """A port a step gives. A `run:` step names its `kind`; a `uses:` step
    names the `slot` of its interface the port is (by default the port's own
    name), and the kind comes from there. `keep`: the run keeps it for
    people to open."""

    model_config = ConfigDict(extra="forbid")

    kind: Kind | None = None
    slot: str | None = None
    keep: bool = False


class StepDef(BaseModel):
    """One step: `uses:` or `run:`, never both.

    `gets`: the ports it takes, as a list of port names, or a mapping of
    slot to port (`{rows: votes}`: the port `votes` as the slot `rows`).
    `gives`: the ports it makes, a mapping of port name to kind for a `run:`
    step (`{votes: table}`), or to the slot it is for a `uses:` step (left
    out: every port its interface gives, under the slot's name)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    id: str
    # What the step is called on screen; `id` stays what it is named by.
    name: str | None = None
    uses: str | None = None
    run: str | None = None
    config: dict[str, Any] = {}
    gets: dict[str, str] = {}
    gives: dict[str, Port] = {}
    # Restricted boolean expression over Value ports (`workflows.conditions`):
    # the step runs only when it is true. "if" is a Python keyword.
    if_: str | None = Field(default=None, alias="if")
    split: Split | None = None
    # May it look things up in the project while it runs (read-only, every
    # query logged on the run)?
    lookups: bool = False
    # Wall-clock budget in seconds for this step; overrides
    # [workflows].step_timeout from config.toml when set.
    timeout: int | None = None

    @model_validator(mode="before")
    @classmethod
    def _ports(cls, data: Any) -> Any:
        """The short forms: `gets` as a list, `gives` as a list or a mapping
        to a kind (`run:`) or a slot (`uses:`)."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        gets = data.get("gets")
        if isinstance(gets, list):
            data["gets"] = {str(p): str(p) for p in gets}
        gives = data.get("gives")
        if isinstance(gives, list):
            gives = {str(p): None for p in gives}
        if isinstance(gives, dict):
            key = "slot" if data.get("uses") is not None else "kind"
            data["gives"] = {
                name: {key: port}
                if isinstance(port, str)
                else ({} if port is None else port)
                for name, port in gives.items()
            }
        return data

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        return check_name("step id", v)

    @field_validator("run")
    @classmethod
    def _run(cls, v: str | None) -> str | None:
        return None if v is None else check_line("`run`", v)

    @field_validator("uses")
    @classmethod
    def _uses(cls, v: str | None) -> str | None:
        from civex.workflows.interface import parse_uses

        if v is not None:
            parse_uses(v)
        return v

    @field_validator("gets")
    @classmethod
    def _gets(cls, v: dict[str, str]) -> dict[str, str]:
        for port in v.values():
            check_name("port", port)
        return v

    @field_validator("gives")
    @classmethod
    def _gives(cls, v: dict[str, Port]) -> dict[str, Port]:
        for port in v:
            check_name("port", port)
        return v

    @model_validator(mode="after")
    def _uses_or_run(self) -> "StepDef":
        if (self.uses is None) == (self.run is None):
            raise ValueError(
                f"step '{self.id}': give either `uses` or `run`, not both or neither"
            )
        if self.run is not None:
            if self.config:
                raise ValueError(
                    f"step '{self.id}': a `run:` step takes no `config`: give "
                    "its options on its command line"
                )
            for name, port in self.gives.items():
                if port.kind is None or port.slot is not None:
                    raise ValueError(
                        f"step '{self.id}': say what kind of port '{name}' is "
                        f"({' | '.join(KINDS)})"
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
    # about no record. One run holds them all. With `schema` and nothing
    # matching, nothing runs.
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
    """A port given when the workflow is started: files chosen, a value typed
    (a `value` nobody gave takes `default`), or a table. Steps get it by its
    name, like any port."""

    model_config = ConfigDict(extra="forbid")

    type: Kind
    label: str | None = None
    description: str | None = None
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
    """What each step may use where it runs (a host enforces all of it; the
    time limit holds everywhere)."""

    model_config = ConfigDict(extra="forbid")

    resources: Resources = Resources()


class Environment(BaseModel):
    """Where the `run:` steps run, on a computer and on the hub alike: an
    `image`, then `layers`, each one command line run with bash on top of
    the one before, with the workflow's folder as the working directory.
    Each layer is kept, so a change builds again from the first line that
    changed."""

    model_config = ConfigDict(extra="forbid")

    image: str
    layers: list[str] = []

    @field_validator("image")
    @classmethod
    def _image_ref(cls, v: str) -> str:
        checked = check_image(v)
        if not checked:
            raise ValueError("`environment.image` names an image")
        return checked

    @field_validator("layers", mode="before")
    @classmethod
    def _lines(cls, v: Any) -> Any:
        if isinstance(v, str):
            raise ValueError("`layers` is a list of commands, one per line")
        return v

    @field_validator("layers")
    @classmethod
    def _each(cls, v: list[str]) -> list[str]:
        if len(v) > MAX_LAYERS:
            raise ValueError(f"at most {MAX_LAYERS} layers")
        return [check_line("a layer", line) for line in v]


#: A site a workflow may reach: a host name (`example.com`), every name under
#: one (`*.example.com`), either with an optional port (`example.com:8443`).
_SITE = re.compile(
    r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}(:\d{1,5})?$"
)
MAX_SITES = 50
#: A secret's name: what the step sees it as, an environment variable.
SECRET_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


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


class Permissions(BaseModel):
    """What a workflow's runs are allowed, in one place, shared by every place
    it runs (what they may change is what their Save steps name). `review`: hold what a run would save until someone approves it.
    `network`: what its setup and steps may reach (`Network`); a host always
    lets setup reach its package sites. `secrets`: names of
    values a hub gives its steps (a computer has none). `computer`: what the
    author says the steps need on a computer, only the workflow's own folder
    (`own_folder`) or `everything`. It is not enforced: on a computer, steps in
    an image see only their work folder and get no internet unless `network` is
    any site, and steps without one run as the person, held to nothing."""

    model_config = ConfigDict(extra="forbid")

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


#: A top-level key reserved for later, refused until then.
_NOT_YET = {"secrets": "`secrets:` isn't supported yet"}


class WorkflowDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal[2]
    name: str
    description: str | None = None
    # Whether its triggers start runs. Off, it runs only when someone starts
    # it (or tries it): a new workflow is made off, so its first run on real
    # data is one someone chose, after trying it.
    enabled: bool = True
    needs: Needs = Needs()
    # Where its `run:` steps run (`Environment`).
    environment: Environment | None = None
    triggers: Triggers | None = None
    # Ports given when it is started, before the first step.
    inputs: dict[str, WorkflowInput] | None = None
    # The ports a run gives as its result, by name.
    outputs: list[str] = []
    # What its runs are allowed (`Permissions`).
    permissions: Permissions = Permissions()
    steps: list[StepDef]

    @model_validator(mode="before")
    @classmethod
    def _reserved(cls, data: Any) -> Any:
        if isinstance(data, dict):
            for key, why in _NOT_YET.items():
                if key in data:
                    raise ValueError(why)
        return data

    @field_validator("inputs")
    @classmethod
    def _input_names(
        cls, v: dict[str, WorkflowInput] | None
    ) -> dict[str, WorkflowInput] | None:
        for name in v or {}:
            check_name("input", name)
        return v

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
        """Sites the environment's layers may reach besides a host's package sites."""
        return list(self.permissions.network.setup)

    @property
    def places(self) -> list[str]:
        """Where this version can run: `hub` (it has no commands, or has an
        environment) and `computers` (always: a computer uses its own tools
        when there is no environment)."""
        commands = any(s.run is not None for s in self.steps)
        return (["hub"] if not commands or self.environment else []) + ["computers"]

    @model_validator(mode="after")
    def _consistent(self) -> "WorkflowDef":
        t = self.triggers
        if t is not None and t.workflow_finished is not None:
            if t.workflow_finished.workflow == self.name:
                raise ValueError(
                    "`workflow_finished` names this workflow itself: it can't "
                    "start when it finishes"
                )
        if t is not None and t.where is not None and record_kind(self) is None:
            raise ValueError(
                "`triggers.where` filters records of one kind, and no trigger "
                "names one (`schema`)"
            )
        if self.permissions.secrets and "hub" not in self.places:
            raise ValueError(
                "secrets are given only on the hub, and this workflow has no environment"
            )
        return self


def record_kind(wf: WorkflowDef) -> str | None:
    """The kind of record the workflow's triggers name; None when none does."""
    t = wf.triggers
    if t is None:
        return None
    for trig in (t.record_created, t.record_updated, t.schedule):
        if trig is not None and trig.schema_name:
            return trig.schema_name
    return None


def can_run_in(wf: WorkflowDef, place: str) -> bool:
    """Whether `wf` runs in `place` ("server": a host; "device": a computer).
    One workflow runs in both: a host runs whatever has no commands or has an
    environment; a computer runs every workflow."""
    if place == "server":
        return "hub" in wf.places
    return "computers" in wf.places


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
    the file has none.

    The result is read again, so what comes back always means what was asked: a
    file that says it some other way (a quoted key, the key twice, one line of
    braces) is written out afresh, without its comments. ValueError when it
    can't be read or still says otherwise."""
    changed = _set_enabled_line(content, enabled)
    if _reads_enabled(changed) is not enabled:
        raw = yaml.safe_load(content)
        if not isinstance(raw, dict):
            raise ValueError("it is not a workflow")
        changed = yaml.dump(
            {**raw, "enabled": enabled},
            Dumper=_NoAliases,
            sort_keys=False,
            allow_unicode=True,
        )
        if _reads_enabled(changed) is not enabled:
            raise ValueError(f"it can't be switched {'on' if enabled else 'off'}")
    return changed


class _NoAliases(yaml.SafeDumper):
    """Repeats what is used twice: a workflow's text may hold no aliases."""

    def ignore_aliases(self, data: Any) -> bool:
        return True


@functools.lru_cache(maxsize=256)
def _reads_enabled(text: str) -> Any:
    """What a workflow's text says its `enabled` is, as reading it finds it
    (None: nothing, or it can't be read). Kept: a host asks of every workflow
    each time it lists them."""
    try:
        raw = yaml.safe_load(text)
    except Exception:  # noqa: BLE001 - not YAML
        return None
    return raw.get("enabled") if isinstance(raw, dict) else None


def _set_enabled_line(content: str, enabled: bool) -> str:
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
    """A workflow from its YAML text. Raises `OldWorkflowFormat` or
    `NeedsNewerCivex` for a file not in this civex's format
    (`workflows.upgrades`), else ValueError for one that doesn't validate."""
    raw = yaml.safe_load(text)
    upgrades.check_format(raw)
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


def commands_in_text(text: str) -> list[str]:
    """Every shell command a workflow's text holds (its steps' `run:`, its environment's
    `setup:`), read without checking the rest."""
    try:
        todo = [yaml.safe_load(text)]
    except Exception:
        return []
    out: list[str] = []
    seen: set[int] = set()  # a small text can name one part very many times
    while todo:
        part = todo.pop()
        if not isinstance(part, dict | list) or id(part) in seen:
            continue
        seen.add(id(part))
        if isinstance(part, dict):
            for key in ("run", "cmd", "setup"):
                value = part.get(key)
                lines = value if isinstance(value, list) else [value]
                out += [v.strip() for v in lines if isinstance(v, str) and v.strip()]
            todo += reversed(list(part.values()))
        else:
            todo += reversed(part)
    return out


def workflow_files(folder: Path) -> list[Path]:
    """The workflow files in `folder`, which may not exist."""
    return sorted(folder.glob("*.yaml")) + sorted(folder.glob("*.yml"))


def load_workflow(path: Path) -> WorkflowDef:
    """The workflow in a file (`parse_workflow`)."""
    return parse_workflow(path.read_text(encoding="utf-8"))
