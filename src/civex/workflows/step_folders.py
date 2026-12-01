"""Reusable step folders: a folder of the workflow's own files that holds a
`step.yaml`, run by any step of the workflow that says `uses: ./folder`.

```yaml
# steps/<workflow>/contour/step.yaml
name: Contour statistics
options:
  threshold: {type: number, label: Threshold, default: 0.5}
run: |
  python stats.py
```

```yaml
- id: stats
  uses: ./contour
  with: {threshold: 0.7}
```

A `uses:` step is turned into an ordinary `run:` step before anything runs
(`resolve_uses`): the folder's commands, the folder as the working directory,
the validated `with:` (defaults filled in) as the step's `params`. Whoever runs
the step, a device or a host's runner, only ever sees the `run:` step.

Only folders of the workflow itself are supported. A reference to another
project (`owner/repo/folder@v1`) is understood, and refused unless the project
has a `StepSource` (`Project.step_source`), which a host may supply to hand
over the folder's files for a reference.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

import yaml

from civex.domain.exceptions import ValidationError

if TYPE_CHECKING:
    from civex.workflows.definition import StepDef, WorkflowDef

#: The file in a step folder that makes it a reusable step.
STEP_FILE = "step.yaml"
#: Where the files of a folder from a `StepSource` are placed in the workspace.
FETCHED_FOLDER = "_uses"
#: The kinds of value an option may take.
OPTION_TYPES = ("string", "number", "integer", "boolean", "choice")

_KEYS = {"name", "description", "image", "options", "files", "run"}
_OPTION_KEYS = {"type", "label", "description", "default", "required", "choices"}
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_SEGMENT = re.compile(r"^[A-Za-z0-9_@+-][A-Za-z0-9_.@+-]*$")
_REMOTE = re.compile(
    r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*@[A-Za-z0-9_.+-]+$"
)


class StepFolderError(ValueError):
    """A step folder, or a step using one, that can't be used: the message says
    what is wrong in words a person writing the workflow can act on."""


class StepSource(Protocol):
    """What a host supplies to let `uses: owner/repo/folder@v1` work: the files
    of the folder a reference names, `{path inside the folder: text}` (with its
    `step.yaml`), or None when there is no such folder. Reading only: it is
    asked at save time and at run time, and may be asked more than once."""

    def step_folder(self, reference: str) -> Mapping[str, str] | None: ...


@dataclass(frozen=True)
class StepOption:
    name: str
    type: str
    label: str
    description: str | None = None
    default: Any = None
    required: bool = True
    choices: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "label": self.label,
            "description": self.description,
            "default": self.default,
            "required": self.required,
            "choices": self.choices,
        }


@dataclass(frozen=True)
class StepFolder:
    """A parsed `step.yaml`."""

    name: str
    run: str
    description: str | None = None
    image: str | None = None
    files: list[str] | None = None
    options: dict[str, StepOption] = field(default_factory=dict)


def _is_from_field(v: Any) -> bool:
    return isinstance(v, dict) and set(v) == {"from_field"}


def _value_problem(opt: StepOption, value: Any) -> str | None:
    """Why `value` isn't a value of the option's type, or None."""
    t = opt.type
    if t == "string" and not isinstance(value, str):
        return "a text"
    if t == "number" and (
        isinstance(value, bool) or not isinstance(value, (int, float))
    ):
        return "a number"
    if t == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
        return "a whole number"
    if t == "boolean" and not isinstance(value, bool):
        return "true or false"
    if t == "choice" and value not in opt.choices:
        return "one of " + ", ".join(str(c) for c in opt.choices)
    return None


def parse_step_yaml(text: str, where: str = STEP_FILE) -> StepFolder:
    """The step folder `text` (a `step.yaml`) describes, or StepFolderError
    saying what is wrong. `where` names the file in the message."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise StepFolderError(f"{where} isn't valid YAML: {e}") from None
    if not isinstance(doc, dict):
        raise StepFolderError(
            f"{where} should be a set of keys (name, options, run, ...)"
        )
    unknown = sorted(str(k) for k in set(doc) - _KEYS)
    if unknown:
        raise StepFolderError(
            f"{where}: '{unknown[0]}' isn't a key of a step "
            f"(use {', '.join(sorted(_KEYS))})"
        )
    run = doc.get("run")
    if not isinstance(run, str) or not run.strip():
        raise StepFolderError(f"{where}: `run` should be the commands to run")
    from civex.workflows.definition import MAX_COMMAND_CHARS, check_image

    if "\0" in run or len(run) > MAX_COMMAND_CHARS:
        raise StepFolderError(
            f"{where}: `run` holds a NUL or is over {MAX_COMMAND_CHARS // 1024} KB"
        )
    for key in ("name", "description"):
        if doc.get(key) is not None and not isinstance(doc[key], str):
            raise StepFolderError(f"{where}: `{key}` should be text")
    image = doc.get("image")
    if image is not None:
        try:
            if not isinstance(image, str):
                raise ValueError("`image` should be an image reference")
            check_image(image)
        except ValueError as e:
            raise StepFolderError(f"{where}: {e}") from None
    files = doc.get("files")
    if files is not None and (
        not isinstance(files, list) or not all(isinstance(f, str) for f in files)
    ):
        raise StepFolderError(f"{where}: `files` should be a list of field names")
    raw_options = doc.get("options") or {}
    if not isinstance(raw_options, dict):
        raise StepFolderError(f"{where}: `options` should list each option by name")
    options: dict[str, StepOption] = {}
    for name, decl in raw_options.items():
        name = str(name)
        if not _NAME.match(name):
            raise StepFolderError(
                f"{where}: option name '{name}' should be letters, digits, '_' and '-'"
            )
        options[name] = _parse_option(where, name, decl)
    return StepFolder(
        name=doc.get("name") or "",
        run=run,
        description=doc.get("description"),
        image=image,
        files=files,
        options=options,
    )


def _parse_option(where: str, name: str, decl: Any) -> StepOption:
    at = f"{where}: option '{name}'"
    if not isinstance(decl, dict):
        raise StepFolderError(f"{at} should be a set of keys (type, label, default)")
    unknown = sorted(str(k) for k in set(decl) - _OPTION_KEYS)
    if unknown:
        raise StepFolderError(
            f"{at}: '{unknown[0]}' isn't a key of an option "
            f"(use {', '.join(sorted(_OPTION_KEYS))})"
        )
    kind = decl.get("type")
    if kind not in OPTION_TYPES:
        raise StepFolderError(
            f"{at}: `type` should be one of {', '.join(OPTION_TYPES)}"
        )
    choices = decl.get("choices") or []
    if kind == "choice":
        if (
            not isinstance(choices, list)
            or not choices
            or not all(
                isinstance(c, (str, int, float)) and not isinstance(c, bool)
                for c in choices
            )
        ):
            raise StepFolderError(f"{at}: a choice needs `choices`, a list of values")
    elif choices:
        raise StepFolderError(f"{at}: `choices` only goes with `type: choice`")
    for key in ("label", "description"):
        if decl.get(key) is not None and not isinstance(decl[key], str):
            raise StepFolderError(f"{at}: `{key}` should be text")
    default = decl.get("default")
    required = decl.get("required")
    if required is not None and not isinstance(required, bool):
        raise StepFolderError(f"{at}: `required` should be true or false")
    opt = StepOption(
        name=name,
        type=kind,
        label=decl.get("label") or name,
        description=decl.get("description"),
        default=default,
        required=(default is None) if required is None else required,
        choices=list(choices),
    )
    if default is not None:
        problem = _value_problem(opt, default)
        if problem:
            raise StepFolderError(f"{at}: `default` {default!r} should be {problem}")
    return opt


def check_with(
    folder: StepFolder, given: Mapping[str, Any], step_id: str
) -> dict[str, Any]:
    """The values of `folder`'s options for a step's `with:`: defaults filled in,
    or StepFolderError for a key that isn't an option, a value of the wrong
    type, or a required option left out. A `{from_field: ...}` value (one
    record's field, read when the step runs) is not type-checked here."""
    at = f"Step '{step_id}'"
    for key in given:
        if key not in folder.options:
            known = ", ".join(folder.options) or "none"
            raise StepFolderError(
                f"{at}: '{key}' isn't an option of {folder.name or 'this step'} "
                f"(its options: {known})"
            )
    values: dict[str, Any] = {}
    for name, opt in folder.options.items():
        if name in given and given[name] is not None:
            value = given[name]
            if not _is_from_field(value):
                problem = _value_problem(opt, value)
                if problem:
                    raise StepFolderError(
                        f"{at}: option '{name}' should be {problem}, not {value!r}"
                    )
            values[name] = value
        elif opt.default is not None:
            values[name] = opt.default
        elif opt.required:
            raise StepFolderError(f"{at}: option '{name}' ({opt.label}) is required")
    return values


def parse_uses(uses: str) -> tuple[str, str]:
    """`("local", "folder/path")` for `./folder/path`, `("remote", reference)` for
    `owner/repo/folder@version`, or StepFolderError."""
    text = (uses or "").strip()
    if text.startswith("./"):
        path = text[2:].rstrip("/")
        parts = path.split("/")
        if not path or any(not _SEGMENT.match(p) or p in (".", "..") for p in parts):
            raise StepFolderError(
                f"`uses: {uses}` should name a folder of the workflow's files "
                "(`./folder`: letters, digits, '-', '_' and '.', no '..')"
            )
        return "local", path
    if _REMOTE.match(text):
        return "remote", text
    raise StepFolderError(
        f"`uses: {uses}` should be `./folder` (a folder of the workflow's "
        "files) or `owner/repo/folder@version`"
    )


@dataclass
class Resolution:
    """`wf` with each `uses:` step made a `run:` step, what could not be
    (`(step id, message)`), and the files of folders from a `StepSource` to
    place in the workspace (`{path in the workspace: text}`)."""

    wf: WorkflowDef
    errors: list[tuple[str, str]] = field(default_factory=list)
    extra_files: dict[str, str] = field(default_factory=dict)


def folder_of(
    uses: str,
    files: Mapping[str, str] | None,
    source: StepSource | None,
    extra: dict[str, str],
) -> tuple[StepFolder, str] | None:
    """The step folder `uses` names and its path in the workspace; None when
    `files` is not known (only the form of the reference is checked then).
    Raises StepFolderError."""
    kind, target = parse_uses(uses)
    if kind == "local":
        if files is None:
            return None
        text = files.get(f"{target}/{STEP_FILE}")
        if text is None:
            raise StepFolderError(
                f"`uses: {uses}`: there is no {STEP_FILE} in the workflow's "
                f"'{target}' folder"
            )
        return parse_step_yaml(text, f"{target}/{STEP_FILE}"), target
    if source is None:
        raise StepFolderError(
            f"`uses: {uses}`: steps from other projects aren't supported yet; "
            "only a folder of this workflow (`./folder`) can be used"
        )
    fetched = source.step_folder(target)
    if fetched is None or STEP_FILE not in fetched:
        raise StepFolderError(f"`uses: {uses}`: no step folder was found there")
    place = f"{FETCHED_FOLDER}/{hashlib.sha256(target.encode()).hexdigest()[:12]}"
    for rel, body in fetched.items():
        extra[f"{place}/{rel}"] = body
    return parse_step_yaml(fetched[STEP_FILE], f"{uses} {STEP_FILE}"), place


def resolve_step(
    step: StepDef,
    files: Mapping[str, str] | None,
    source: StepSource | None,
    extra: dict[str, str],
) -> StepDef | None:
    """`step` as a `run:` step (None when `files` is unknown). StepFolderError
    when it can't be."""
    spec = step.run
    assert spec is not None and spec.uses is not None
    found = folder_of(spec.uses, files, source, extra)
    if found is None:
        return None
    folder, place = found
    values = check_with(folder, spec.with_, step.id)
    if spec.setup and not (spec.image or folder.image):
        raise StepFolderError(
            f"Step '{step.id}': `setup` goes with `image`, and neither the step "
            "nor its step.yaml names one"
        )
    resolved = spec.model_copy(
        update={
            "command": folder.run,
            "working_directory": place,
            "params": values,
            "uses": None,
            "with_": {},
            "image": spec.image or folder.image,
            "files": spec.files if spec.files is not None else folder.files,
        }
    )
    return step.model_copy(update={"run": resolved})


def resolve_uses(
    wf: WorkflowDef,
    files: Mapping[str, str] | None,
    source: StepSource | None = None,
) -> Resolution:
    """`wf` with every `uses:` step turned into the `run:` step it stands for.
    `files` is `{path: text}` of the workflow's own files, relative to its folder
    (`None`: not known, so only the form of each reference is checked)."""
    out = Resolution(wf)
    if not any(s.run is not None and s.run.uses for s in wf.steps):
        return out
    steps: list[StepDef] = []
    for step in wf.steps:
        if step.run is not None and step.run.uses is not None:
            try:
                step = resolve_step(step, files, source, out.extra_files) or step
            except StepFolderError as e:
                text = str(e)
                out.errors.append(
                    (
                        step.id,
                        text
                        if text.startswith("Step '")
                        else f"Step '{step.id}': {text}",
                    )
                )
        steps.append(step)
    out.wf = wf.model_copy(update={"steps": steps})
    return out


def relative_files(folder: str | None, files: Mapping[str, str]) -> dict[str, str]:
    """`files` ({path under `_civex`: text}) as the workspace has them, inside the
    workflow's folder `folder` (its stem) and relative to it."""
    from civex.workflows.workspace import placed_path

    if not folder:
        return {}
    from civex.domain.library import workflow_folder

    prefix = workflow_folder(folder)
    return {placed_path(folder, p): t for p, t in files.items() if p.startswith(prefix)}


def resolve_for_run(wf: WorkflowDef, ctx: Any) -> WorkflowDef:
    """`wf` ready to run in `ctx`: its `uses:` steps resolved against the
    workflow's files as the run sees them (the saved ones, and a trial's unsaved
    over them). A folder that can't be used is a ValidationError saying why, so
    a workflow saved before its step folder changed fails at that step, not
    obscurely."""
    if not any(s.run is not None and s.run.uses for s in wf.steps):
        return wf
    files_of = getattr(ctx, "workspace_files", None)
    files = relative_files(
        getattr(ctx, "workflow_folder", None), files_of() if files_of else {}
    )
    res = resolve_uses(wf, files, getattr(ctx, "step_source", None))
    if res.errors:
        raise ValidationError("; ".join(m for _, m in res.errors))
    if res.extra_files and hasattr(ctx, "uses_files"):
        ctx.uses_files = dict(res.extra_files)
    return res.wf


def step_folders(files: Mapping[str, str]) -> list[dict[str, Any]]:
    """The step folders among `files` (relative to the workflow's folder), each as
    `{path, name, description, image, options}`, or `{path, error}` for a
    `step.yaml` that can't be read. For the builder's form."""
    found: list[dict[str, Any]] = []
    for rel in sorted(files):
        if not rel.endswith("/" + STEP_FILE):
            continue
        path = rel[: -len(STEP_FILE) - 1]
        try:
            f = parse_step_yaml(files[rel], rel)
        except StepFolderError as e:
            found.append({"path": path, "error": str(e)})
            continue
        found.append(
            {
                "path": path,
                "name": f.name or path.rsplit("/", 1)[-1],
                "description": f.description,
                "image": f.image,
                "options": [o.to_dict() for o in f.options.values()],
            }
        )
    return found
