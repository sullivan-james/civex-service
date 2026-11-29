from __future__ import annotations

import copy
import re
from pathlib import Path

from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from civex.workflows import upgrades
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
_CACHE_DIR = re.compile(r"^/[A-Za-z0-9_./-]+$")


class StepCache(BaseModel):
    """Directories a step keeps between runs (a package cache), keyed by the
    contents of `key` files (a lockfile, `requirements.txt`, relative to
    `_civex/`) and the step's setup: change the lockfile and the cache starts
    empty. Never shared between projects. civex mounts it for a container step
    on this machine; a host stores and evicts it as it sees fit."""

    dirs: list[str]
    key: list[str] = []

    @field_validator("dirs")
    @classmethod
    def _dirs(cls, v: list[str]) -> list[str]:
        # Where it is mounted inside the container: a plain absolute path, no
        # `:` or `,` (which `--volume` reads as options) and no `..`.
        for d in v:
            if not _CACHE_DIR.match(d) or ".." in d.split("/"):
                raise ValueError(
                    f"cache dir '{d}' must be a plain absolute path "
                    "(letters, digits, `_ . / -`)"
                )
        return v

    @field_validator("key")
    @classmethod
    def _key(cls, v: list[str]) -> list[str]:
        # Files read to name the cache: inside the project's _civex folder.
        for k in v:
            parts = k.replace("\\", "/").split("/")
            if k.startswith(("/", "\\")) or ".." in parts or ":" in k or not k:
                raise ValueError(f"cache key file '{k}' must be a path inside _civex")
        return v


#: Most folders and most key files one job cache names.
MAX_CACHE_PATHS = 10


class JobCache(BaseModel):
    """What the workflow keeps between runs: folders (`paths`, relative to the
    workspace, e.g. `.cache/pip` or `node_modules`) restored before the first
    `run:` step and saved after the job's steps passed, found again by `key`
    (files of the workflow's own folder, e.g. `requirements.txt`; the cache
    starts empty when one changes). The job sets `XDG_CACHE_HOME` to
    `.cache` in the workspace, so a tool that honours it (pip, uv, go) caches
    in `.cache/<tool>` with no further setting. Only regular files and folders
    are kept (links are not). Where the cache lives, how much of it and for
    how long is the host's decision; a device keeps none."""

    paths: list[str]
    key: list[str] = []

    @field_validator("paths")
    @classmethod
    def _paths(cls, v: list[str]) -> list[str]:
        if not v or len(v) > MAX_CACHE_PATHS:
            raise ValueError(f"`cache.paths` names 1 to {MAX_CACHE_PATHS} folders")
        for d in v:
            parts = d.split("/")
            if (
                not _WORKDIR.match(d)
                or d.startswith("/")
                or any(p in ("", ".", "..") for p in parts)
            ):
                raise ValueError(
                    f"cache path '{d}' must be a folder inside the workspace "
                    "(no leading '/', no '..'; for example `.cache/pip`)"
                )
        return v

    @field_validator("key")
    @classmethod
    def _key(cls, v: list[str]) -> list[str]:
        if len(v) > MAX_CACHE_PATHS:
            raise ValueError(f"`cache.key` names at most {MAX_CACHE_PATHS} files")
        for k in v:
            parts = k.split("/")
            if (
                not k
                or k.startswith("/")
                or "\\" in k
                or any(p in ("", ".", "..") for p in parts)
            ):
                raise ValueError(
                    f"cache key file '{k}' must be a file of the workflow's own folder"
                )
        return v


class Lookup(BaseModel):
    """A file fetched from another collection, keyed on a value: `from` the
    collection, the record whose fields equal `where` (a value may be
    `"{context.name}"`, a value the step's `context` gives), and its `file`
    field. Each distinct key is resolved once per run; the file is staged under
    `in/lookup/<name>/<key>/`. With nothing matching, the record fails
    (`missing: fail`) or is left out of the step (`missing: skip`)."""

    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    where: dict[str, Any]
    file: str
    # The kind of record to find, when more than one kind in the collection has
    # the `where` fields and the `file` field.
    schema_name: str | None = Field(default=None, alias="schema")
    missing: Literal["fail", "skip"] = "fail"


#: Most child records one run stages for a step (`children:`); more is an error.
MAX_CHILDREN = 10_000


class ChildSpec(BaseModel):
    """What a step is given of one kind of child record: the records of schema
    `children:` names that sit directly under the run's records. `where` keeps
    those whose fields equal the values (`{label: whistle}`), `files` names the
    file fields whose bytes are staged for the children (default: none, only
    their fields), `limit` is the most children of this kind one run may stage
    (at most `MAX_CHILDREN`); more is an error, never a silent cut."""

    where: dict[str, Any] = {}
    files: list[str] = []
    limit: int = Field(default=MAX_CHILDREN, ge=1, le=MAX_CHILDREN)

    model_config = ConfigDict(extra="forbid")


def check_children(v: Any) -> Any:
    """`children:` as written: a list of schema names, or a mapping from schema
    name to its `ChildSpec` (an empty entry is the defaults)."""
    if isinstance(v, list):
        if not all(isinstance(n, str) for n in v) or len(set(v)) != len(v):
            raise ValueError("`children` lists each schema name once")
        return {n: {} for n in v}
    if isinstance(v, dict):
        return {k: ({} if x is None else x) for k, x in v.items()}
    return v


_PLACEHOLDER = re.compile(r"\{context\.([A-Za-z_][\w-]*)\}")
_PATH = re.compile(r"^[A-Za-z_][\w-]*\.[A-Za-z_][\w-]*$")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SHELL = re.compile(r"^[A-Za-z0-9_./+-]+( [A-Za-z0-9_./=+-]+){0,4}$")
_WORKDIR = re.compile(r"^[A-Za-z0-9_.@+-][A-Za-z0-9_./@+-]*$")
#: Most characters one shell step's commands may hold.
MAX_COMMAND_CHARS = 64 * 1024
#: Most bytes one environment value may hold.
MAX_ENV_VALUE = 8 * 1024
#: Most variables one `env:` may set.
MAX_ENV_VARS = 100


def check_image(v: str | None) -> str | None:
    """An image reference as written in a workflow, or ValueError."""
    if v is not None and not _IMAGE.match(v):
        raise ValueError(
            f"'{v}' isn't an image reference (no spaces, and it can't start with '-')"
        )
    return v


def check_env(env: dict[str, Any]) -> dict[str, str]:
    """An `env:` mapping as strings (a number or a flag in YAML is its text), its
    names plain variable names. `CIVEX_*` names are the host's own."""
    if len(env) > MAX_ENV_VARS:
        raise ValueError(f"`env` sets {len(env)} variables: the most is {MAX_ENV_VARS}")
    out: dict[str, str] = {}
    for name, value in env.items():
        if not isinstance(name, str) or not _ENV_NAME.match(name):
            raise ValueError(f"env name '{name}' must be letters, digits and '_'")
        if name.upper().startswith("CIVEX_"):
            raise ValueError(f"env '{name}': names starting with CIVEX_ are reserved")
        if isinstance(value, bool):
            value = "true" if value else "false"
        elif isinstance(value, (int, float)):
            value = str(value)
        if not isinstance(value, str):
            raise ValueError(f"env '{name}' must be a text, number or true/false")
        if "\0" in value or len(value.encode("utf-8")) > MAX_ENV_VALUE:
            raise ValueError(
                f"env '{name}' holds a NUL or is over {MAX_ENV_VALUE // 1024} KB"
            )
        out[name] = value
    return out


class StepRun(BaseModel):
    """A step that is a program speaking the step contract: a `script` (a file,
    relative to `_civex/`: Python with `civex_plugin_sdk.step`), an `image` (a
    container image, ideally pinned by digest), or both. A script with an image
    runs in that image (the environment it needs); where steps don't run in
    containers the image is not used and the script runs under uv. An image
    with no `script` and no `cmd` speaks the contract itself; with `cmd` it
    is an existing program run once per record: `{in.<field>}` is that
    record's file in a file field, `{out.<name>}` an output file, whose
    extension `outputs` gives (`outputs: {audio: wav}`) and which is saved to
    the record's field of that name, `{param.<name>}` a parameter, `{id}`
    the record id."""

    script: str | None = None
    image: str | None = None
    cmd: list[str] | None = None
    # Shell commands (`run: |` on the step): written to a file and run with
    # `bash -e` (or `shell`, one more program and its options, the file's path
    # added last) in the workspace, the workflow's own files, as the working
    # directory (or `working-directory` inside it). stdout and stderr go to the
    # log; the step passes when the commands exit 0. `env` adds to the
    # environment (the workflow's `env` first, the step's over it). A script
    # takes `env` too.
    command: str | None = None
    shell: str | None = None
    working_directory: str | None = Field(default=None, alias="working-directory")
    env: dict[str, str] = {}
    # `continue-on-error: true` (commands only): the step failing does not stop
    # the job or the run; it is reported as failed and the next step runs.
    continue_on_error: bool = Field(default=False, alias="continue-on-error")
    params: dict = {}
    outputs: dict[str, str] = {}
    # Which file fields are staged for the step: only these (default: all of
    # them). Name them, so a step that needs one audio field is not given every
    # large file on the record.
    files: list[str] | None = None
    # Lines run once on top of `image` (`pip install librosa`): the result is
    # kept, found again by `setup_hash()` (the lines and the base image), so a
    # change to either builds it again and nothing else does. Building it
    # somewhere else is the host's business; here civex builds it with docker.
    setup: list[str] = []
    cache: StepCache | None = None
    # Fields of the records above the input, one `name: schema.field` each
    # (`location: encounter.location`): every record the step gets carries
    # `context.location`, looked up for the whole batch (one query per level of
    # the tree, never one per record).
    context: dict[str, str] = {}
    lookup: dict[str, Lookup] = {}
    # Child records of the run's records, one schema each (`[selection]`, or a
    # mapping with `where`, `files`, `limit`): staged in `$CIVEX_CHILDREN`,
    # and their changes applied like the records'. Needs the workflow's
    # `record_schema`, and a schema directly beneath it.
    children: dict[str, ChildSpec] = {}
    # `context.<name>`: split a batch into groups sharing that value, the step
    # run once per group (so a lookup's file is loaded once for its group).
    group_by: str | None = None

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("children", mode="before")
    @classmethod
    def _children(cls, v: Any) -> Any:
        return check_children(v)

    @field_validator("command")
    @classmethod
    def _command(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not v.strip():
            raise ValueError("`run` has no commands in it")
        if "\0" in v or len(v) > MAX_COMMAND_CHARS:
            raise ValueError(
                f"`run` holds a NUL or is over {MAX_COMMAND_CHARS // 1024} KB of text"
            )
        return v

    @field_validator("shell")
    @classmethod
    def _shell(cls, v: str | None) -> str | None:
        if v is not None and not _SHELL.match(v):
            raise ValueError(
                f"shell '{v}' should be a program and a few options "
                "(`bash`, `sh`, `python`, `bash --noprofile`)"
            )
        return v

    @field_validator("working_directory")
    @classmethod
    def _workdir(cls, v: str | None) -> str | None:
        if v is None:
            return v
        parts = v.split("/")
        if (
            not _WORKDIR.match(v)
            or v.startswith("/")
            or any(p in ("", "..") for p in parts)
        ):
            raise ValueError(
                f"working-directory '{v}' must be a folder inside the workspace "
                "(no leading '/', no '..')"
            )
        return v

    @field_validator("env", mode="before")
    @classmethod
    def _env(cls, v: Any) -> Any:
        return check_env(v) if isinstance(v, dict) else v

    @field_validator("image")
    @classmethod
    def _image_ref(cls, v: str | None) -> str | None:
        return check_image(v)

    @field_validator("setup")
    @classmethod
    def _one_line_each(cls, v: list[str]) -> list[str]:
        if any("\n" in line or "\r" in line for line in v):
            raise ValueError("each `setup` entry is one line")
        return v

    @model_validator(mode="after")
    def _one_kind(self) -> "StepRun":
        if self.command is not None:
            if self.script is not None or self.cmd is not None:
                raise ValueError(
                    "`run` commands go with neither `script` nor `cmd` (they are "
                    "the program)"
                )
        elif self.shell is not None or self.working_directory is not None:
            raise ValueError("`shell` and `working-directory` go with `run` commands")
        elif self.script is None and self.image is None:
            raise ValueError(
                "a step needs `run` commands, a `script`, an `image`, or an `image` "
                "and a `script`"
            )
        if self.continue_on_error and self.command is None:
            raise ValueError("`continue-on-error` goes with `run` commands")
        if self.env and self.command is None and self.script is None:
            raise ValueError("`env` goes with `run` commands or a `script`")
        if self.cmd is not None and (self.image is None or self.script is not None):
            raise ValueError(
                "`cmd` goes with `image` and no `script` (a script is the program)"
            )
        if self.children and self.cmd is not None:
            raise ValueError("`children` goes with `run` commands or a `script`")
        if self.outputs and self.cmd is None:
            raise ValueError("`outputs` goes with `cmd`")
        for name, path in self.context.items():
            if not _PATH.match(path):
                raise ValueError(
                    f"context '{name}': '{path}' should look like schema.field"
                )
        for name, lk in self.lookup.items():
            for value in lk.where.values():
                for ref in (
                    _PLACEHOLDER.findall(value) if isinstance(value, str) else []
                ):
                    if ref not in self.context:
                        raise ValueError(
                            f"lookup '{name}' uses {{context.{ref}}}, which `context` doesn't give"
                        )
        if self.group_by is not None:
            if not self.group_by.startswith("context.") or (
                self.group_by[len("context.") :] not in self.context
            ):
                raise ValueError(
                    "`group_by` must be `context.<name>` of a `context` entry"
                )
        if self.setup and self.image is None:
            raise ValueError("`setup` goes with `image`")
        return self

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
    plugin: str = RUN_STEP_PLUGIN
    # Set: the step is a program (see StepRun), not a plugin.
    run: StepRun | None = None
    config: dict = {}
    inputs: dict[str, str] = {}  # input_name → "step_id.output_name"
    # Wall-clock budget in seconds for this step's plugin run; overrides
    # [plugins].default_timeout_seconds from config.toml when set. Only
    # consulted for subprocess/container-tier plugins.
    timeout: int | None = None
    # Restricted boolean expression (see workflows/conditions.py) gating
    # whether the executor dispatches this step at all. "if" is a Python
    # keyword, hence the alias.
    if_: str | None = Field(default=None, alias="if")

    @model_validator(mode="before")
    @classmethod
    def _shell_form(cls, data: Any) -> Any:
        """`run: |` with the commands as text: the step's other keys that belong
        to the program (`image`, `shell`, `env`, `working-directory`, `setup`,
        `cache`, ...) are the `run:` block's, written beside it as in
        GitHub's workflow files. `run:` as a mapping stays as it was."""
        if not isinstance(data, dict) or not isinstance(data.get("run"), str):
            return data
        own = {"id", "plugin", "run", "config", "inputs", "timeout", "if"}
        data = dict(data)
        block: dict[str, Any] = {"command": data.pop("run")}
        for key in list(data):
            if key not in own:
                block[key] = data.pop(key)
        known = {f.alias or n for n, f in StepRun.model_fields.items()} | set(
            StepRun.model_fields
        )
        unknown = sorted(set(block) - known)
        if unknown:
            raise ValueError(
                f"step '{data.get('id')}': '{unknown[0]}' isn't a key of a `run:` step"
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
    host that runs workflows for a project (`runs_on: server`) acts on it: it
    ticks and starts the run. A device never does."""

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


class Triggers(BaseModel):
    record_created: RecordEventTrigger | None = None
    record_updated: RecordEventTrigger | None = None
    schedule: ScheduleTrigger | None = None


class WorkflowInput(BaseModel):
    """Declares a named input that can be supplied when running a workflow manually.

    type: "files"  → list of FileRef dicts (resolved from paths/globs by the caller)
          "value"  → arbitrary scalar passed through as-is
    """

    type: str  # "files" | "value"
    label: str | None = None
    description: str | None = None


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
    for more. Left out, nothing is checked. `network`: "none" (the default) or
    the hosts it may reach; civex can't confine a device, so this is for a host
    that can. `secrets`: names of values the host injects; a device has none,
    so only `runs_on: server` may name any."""

    capabilities: list[str] | None = None
    network: Literal["none"] | list[str] = "none"
    secrets: list[str] = []
    resources: Resources = Resources()


class WorkflowDef(BaseModel):
    name: str
    description: str | None = None
    # Whether its triggers start runs. Off, it runs only when someone starts
    # it (or tries it): a new workflow is made off, so its first run on real
    # data is one someone chose, after trying it. A file without the key is
    # on, as every workflow was before the key existed.
    enabled: bool = True
    # Where it runs: on a person's device (the default: what a workflow has
    # always done), or on a server that runs workflows for the project. In
    # exactly one place: the other leaves it alone, and refuses to run it.
    runs_on: Literal["device", "server"] = "device"
    # A trigger that matches many records at once (a push, an import, a bulk
    # edit) starts one run holding all of them, not one run per record.
    batch: bool = False
    needs: Needs = Needs()
    # Variables every `run:` step with commands or a script starts with (a
    # step's own `env` wins).
    env: dict[str, str] = {}
    # The container image `run:` and `script` steps run in when they name none
    # of their own (a step's `image` wins): one image for the whole job.
    image: str | None = None
    # Folders the job keeps between runs (see `JobCache`).
    cache: JobCache | None = None
    # `children:` for every `run:` command or script step that sets none of
    # its own (see `StepRun.children`).
    children: dict[str, ChildSpec] = {}
    triggers: Triggers | None = None
    record_schema: str | None = (
        None  # schema the anchor record must have; enforced on manual runs
    )
    inputs: dict[str, WorkflowInput] | None = None
    steps: list[StepDef]

    @field_validator("env", mode="before")
    @classmethod
    def _env(cls, v: Any) -> Any:
        return check_env(v) if isinstance(v, dict) else v

    @field_validator("image")
    @classmethod
    def _image_ref(cls, v: str | None) -> str | None:
        return check_image(v)

    @field_validator("children", mode="before")
    @classmethod
    def _children(cls, v: Any) -> Any:
        return check_children(v)

    @model_validator(mode="after")
    def _consistent(self) -> "WorkflowDef":
        if (self.children or any(s.run and s.run.children for s in self.steps)) and (
            not self.record_schema
        ):
            raise ValueError(
                "`children` needs `record_schema`: the kind of record whose "
                "children are staged"
            )
        if self.cache is not None and not any(
            s.run is not None and s.run.command is not None for s in self.steps
        ):
            raise ValueError("`cache` goes with a workflow that has `run:` commands")
        t = self.triggers
        if t is not None and t.schedule is not None and self.runs_on != "server":
            raise ValueError(
                "a schedule needs `runs_on: server`: a device has no clock to "
                "start it by"
            )
        if self.batch and (t is None or not (t.record_created or t.record_updated)):
            raise ValueError(
                "`batch: true` groups the records a record_created or "
                "record_updated trigger matches, and this workflow has none"
            )
        if self.needs.secrets and self.runs_on != "server":
            raise ValueError("secrets are only available to `runs_on: server`")
        return self


def effective_run(wf: WorkflowDef, spec: StepRun) -> StepRun:
    """The step's `run:` as it is run: the workflow's `image` for a commands or
    script step that names none, and the workflow's `env` under the step's own.
    The one place a host and the executor read these from."""
    update: dict[str, Any] = {}
    if (
        spec.image is None
        and wf.image
        and (spec.command is not None or spec.script is not None)
    ):
        update["image"] = wf.image
    if wf.env and (spec.command is not None or spec.script is not None):
        update["env"] = {**wf.env, **spec.env}
    if (
        wf.children
        and not spec.children
        and (spec.command is not None or spec.script is not None)
    ):
        update["children"] = wf.children
    return spec.model_copy(update=update) if update else spec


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


def load_workflow(path: Path) -> WorkflowDef:
    """The workflow in a file. A file written for older steps is upgraded and
    rewritten here (its old text kept as `<name>.yaml.bak`): see
    `workflows.upgrades`."""
    raw, _ = upgrades.upgrade_file(path, path.read_text(encoding="utf-8"))
    return WorkflowDef.model_validate(raw)
