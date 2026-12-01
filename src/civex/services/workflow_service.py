"""Workflow YAML file management: list, read, validate, save, delete.

Single source of truth for workflow file I/O -- previously duplicated
independently in server/routers/workflows.py and the AI list_workflows/
save_workflow tools (CIVEX-54).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any


from civex.domain.exceptions import (
    NotFoundError,
    ValidationError,
    WorkflowValidationError,
)
from civex.workflows.contract_validation import (
    INPUT_STEP_ID,
    ContractError,
    validate_workflow_contracts,
)
from civex.workflows.definition import (
    write_step_image,
    WorkflowDef,
    load_workflow,
    parse_workflow,
    set_enabled_text,
)
from civex.workflows.upgrades import NeedsNewerCivex, WorkflowUpgradeError, upgrade_text
from civex.workflows.builtins import BUILTINS
from civex.workflows.executor import topological_sort
from civex.workflows.step_folders import resolve_uses

log = logging.getLogger(__name__)

_SAFE_STEM = re.compile(r"^[\w-]+$")

ActiveJobCounter = Callable[[str], int]


class WorkflowService:
    def __init__(
        self,
        civex_dir: Path,
        active_job_counter: ActiveJobCounter,
        lookup_checker: Callable[[str], str | None] | None = None,
        children_checker: Callable[[str, str], str | None] | None = None,
        require_step_image: bool = False,
        step_source: Any = None,
        image_resolver: Any = None,
    ) -> None:
        """`active_job_counter` is called fresh per delete rather than
        held as a snapshot -- it backs the pre-delete "used by" check, which
        needs the job queue's state at delete time, not at service
        construction time."""
        self._dir = civex_dir / "workflows"
        #: `[workflows]` limits for files that are not text; the context sets the project's.
        from civex.config import WorkflowsConfig

        self._config_workflows = WorkflowsConfig()
        self._active_job_counter = active_job_counter
        # Why a collection a step looks files up in can't be used by whoever is
        # saving (it isn't there, or they may not read it); None when fine.
        self._lookup_checker = lookup_checker
        self._children_checker = children_checker
        # The host runs steps in a container image only (`Project.
        # require_step_image`): a step must name one.
        self._require_step_image = require_step_image
        self._image_resolver = image_resolver
        # `workflows.step_folders.StepSource` of the project, or None.
        self._step_source = step_source

    def list_defs(self) -> list[tuple[Path, WorkflowDef]]:
        """Every parseable workflow file as (path, parsed def). Files that
        fail to parse are silently skipped -- matches the pre-existing
        behavior of the router's workflow list/run lookups."""
        if not self._dir.exists():
            return []
        results = []
        for path in sorted(self._dir.glob("*.yaml")) + sorted(self._dir.glob("*.yml")):
            try:
                results.append((path, load_workflow(path)))
            except (NeedsNewerCivex, WorkflowUpgradeError) as e:
                # Not hidden: it works on another computer, and this one must
                # say why it doesn't (its triggers don't run here).
                log.warning("Workflow %s was not loaded: %s", path.name, e)
            except Exception:
                continue
        return results

    def find_by_name(self, name: str) -> WorkflowDef | None:
        """Match by workflow name or filename stem. A workflow that needs a
        newer civex than this one is refused (`NeedsNewerCivex`) rather than
        reported missing."""
        for path, wf in self.list_defs():
            if wf.name == name or path.stem == name:
                return wf
        by_stem = self.find_path(name)
        if by_stem is not None:
            try:
                load_workflow(by_stem)  # says why it can't be used
            except (NeedsNewerCivex, WorkflowUpgradeError) as e:
                raise ValidationError(str(e))
            except Exception:
                return None
        return None

    def stem_of(self, name: str) -> str:
        """The file stem of the workflow called `name` (by stem or by its `name:`),
        which names its own folder (`steps/<stem>/`); `name` itself when no saved
        workflow has it (one being tried before it is saved)."""
        defs = self.list_defs()
        if any(path.stem == name for path, _ in defs):
            return name
        return next((path.stem for path, wf in defs if wf.name == name), name)

    def find_path(self, stem: str) -> Path | None:
        for ext in ("yaml", "yml"):
            p = self._dir / f"{stem}.{ext}"
            if p.exists():
                return p
        return None

    def get(self, stem: str) -> tuple[Path, WorkflowDef, str]:
        """Raw content + parsed def for one workflow.

        Raises NotFoundError if the stem doesn't exist, ValidationError if
        the YAML doesn't parse.
        """
        path = self.find_path(stem)
        if path is None:
            raise NotFoundError(f"Workflow '{stem}' not found")
        try:
            wf = load_workflow(path)
        except NeedsNewerCivex as e:
            raise ValidationError(str(e))
        except Exception as e:
            raise ValidationError(f"Invalid workflow YAML: {e}")
        # What is on disk now: load_workflow may have upgraded the file.
        return path, wf, path.read_text(encoding="utf-8")

    def list_raw(self) -> list[dict]:
        """[{"filename", "content"}] for every *.yaml file, or {"filename",
        "error"} for one that fails to read -- for the AI list_workflows
        tool, which wants full source text rather than parsed metadata."""
        if not self._dir.exists():
            return []
        results = []
        for path in sorted(self._dir.glob("*.yaml")):
            try:
                results.append(
                    {"filename": path.name, "content": path.read_text(encoding="utf-8")}
                )
            except Exception as e:
                results.append({"filename": path.name, "error": str(e)})
        return results

    def validate(self, stem: str, content: str) -> WorkflowDef:
        """Check stem format, YAML validity, every step against the contract
        its plugin declared, and the step graph itself (unresolvable
        references, dependency cycles), without writing anything.

        The graph check is a dry-run of the same
        `civex.workflows.executor.topological_sort` the executor runs
        against a live trigger -- so a cycle or a dangling reference fails
        here, at save time, with a per-step message, instead of only
        surfacing when a trigger fires (CIVEX-108).

        Errors are reported together rather than one at a time -- whoever is
        fixing them (often the AI's save_workflow tool) would otherwise have
        to resubmit once per error.

        Raises ValidationError on a bad stem or unparseable YAML;
        WorkflowValidationError (carrying structured per-step errors,
        CIVEX-109) on a contract violation.
        """
        if not _SAFE_STEM.match(stem):
            raise ValidationError(
                "stem must contain only letters, numbers, hyphens, and underscores"
            )
        return self.check(content, stem)

    def _script_file(self, path: str) -> Path:
        from civex.domain.library import SCRIPT, SCRIPT_FOLDER, name_problem

        problem = name_problem(SCRIPT, path)
        if problem:
            raise ValidationError(problem)
        base = self._dir.parent.resolve()
        target = (base / path).resolve()
        if not target.is_relative_to(base / SCRIPT_FOLDER):
            raise ValidationError(f"'{path}' isn't a place for a step script")
        return target

    def list_files(self, stem: str) -> list[str]:
        """The paths under `_civex/` of the workflow's own files (its folder)."""
        from civex.workflows.workspace import read_folder

        return sorted(read_folder(self._dir.parent, stem))

    def read_script(self, path: str) -> str | None:
        """The text of a step script under `_civex/`, or None when there is none."""
        target = self._script_file(path)
        if not target.is_file():
            return None
        try:
            return target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise ValidationError(f"'{path}' is not a text file")

    def write_script(
        self, path: str, content: str, base_version: int | None = None
    ) -> None:
        """Save a step script (a file a workflow's `run.script` names)."""
        from civex.domain.library import SCRIPT, content_problem

        problem = content_problem(SCRIPT, path, content)
        if problem:
            raise ValidationError(problem)
        target = self._script_file(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def _folder_file(self, path: str) -> Path:
        """Where a file of a workflow's folder (`steps/<workflow>/...`, any kind of file) is
        on this machine, checked as a place to write."""
        from civex.domain.library import SCRIPT_FOLDER, binary_name_problem

        problem = binary_name_problem(path)
        if problem:
            raise ValidationError(problem)
        base = self._dir.parent.resolve()
        target = (base / path).resolve()
        if not target.is_relative_to(base / SCRIPT_FOLDER):
            raise ValidationError(f"'{path}' isn't a place for a workflow's file")
        return target

    def list_binaries(self, stem: str) -> list[dict[str, Any]]:
        """The workflow's files that are not editable text: `{path, size}` (plain files
        in its folder, never hashed or stored here)."""
        from civex.workflows.workspace import read_folder_binaries

        return [
            {"path": p, "size": i["size"], "version": None}
            for p, i in sorted(read_folder_binaries(self._dir.parent, stem).items())
        ]

    async def write_file(
        self,
        path: str,
        chunks: Any,
        declared: int | None = None,
        base_version: int | None = None,
    ) -> dict[str, Any]:
        """Save a file of the workflow's folder from a stream, as a plain file next to
        its scripts (written beside it and moved into place, a chunk at a time). Limits
        are the same as a host's: `[workflows] max_file_mb` and `max_files_mb`."""
        import os
        import tempfile

        from civex.domain.library import SNIFF_BYTES, is_binary
        from civex.services.workflow_files import Limits, open_upload, whole
        from civex.workflows.workspace import read_folder_binaries

        target = self._folder_file(path)
        wf = self._config_workflows
        stem = path.split("/")[1]
        others = sum(
            i["size"]
            for p, i in read_folder_binaries(self._dir.parent, stem).items()
            if p != path
        )
        limits = Limits(
            file=wf.max_file_mb * 1024 * 1024,
            room=max(0, wf.max_files_mb * 1024 * 1024 - others),
            total=wf.max_files_mb * 1024 * 1024,
        )
        opened = await open_upload(chunks, limits, declared)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".upload-", dir=target.parent)
        size = 0
        try:
            with os.fdopen(fd, "wb") as out:
                async for chunk in whole(opened, limits, declared):
                    out.write(chunk)
                    size += len(chunk)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        with target.open("rb") as f:
            head = f.read(SNIFF_BYTES)
        return {
            "path": path,
            "binary": is_binary(head, size),
            "size": size,
            "version": None,
        }

    def open_file(self, path: str) -> tuple[str, int, Any]:
        """`(filename, size, chunks)` of a file of the workflow's folder, for a download."""
        target = self._folder_file(path)
        if not target.is_file() or target.is_symlink():
            raise NotFoundError(f"There is no file '{path}'.")

        def chunks() -> Any:
            with target.open("rb") as f:
                while block := f.read(1024 * 1024):
                    yield block

        return target.name, target.stat().st_size, chunks()

    def delete_script(self, path: str) -> None:
        """Remove a step script or a file of a workflow's own folder."""
        target = self._folder_file(path)
        if not target.is_file():
            raise NotFoundError(f"There is no file '{path}'.")
        target.unlink()

    def lookup_errors(self, wf: WorkflowDef) -> list[ContractError]:
        """The lookups of `wf` in a collection that isn't there, or that the
        person saving (or installing) may not read."""
        errors: list[ContractError] = []
        if self._lookup_checker is None:
            return errors
        for step in wf.steps:
            for name, lk in (step.run.lookup if step.run else {}).items():
                why = self._lookup_checker(lk.from_)
                if why:
                    errors.append(
                        ContractError(
                            step=step.id,
                            message=f"Step '{step.id}' lookup '{name}': {why}",
                        )
                    )
        return errors

    def children_errors(self, wf: WorkflowDef) -> list[ContractError]:
        """The `children:` that name a schema that is not directly beneath the
        workflow's `record_schema`."""
        errors: list[ContractError] = []
        if self._children_checker is None or not wf.record_schema:
            return errors
        places: list[tuple[str | None, list[str]]] = [(None, list(wf.children))]
        places += [(s.id, list(s.run.children)) for s in wf.steps if s.run]
        for step, found in places:
            for name in found:
                why = self._children_checker(wf.record_schema, name)
                if why:
                    errors.append(
                        ContractError(step=step, message=f"`children` '{name}': {why}")
                    )
        return errors

    def image_errors(self, wf: WorkflowDef) -> list[ContractError]:
        """The `run` steps with no `image`, where the host needs one."""
        if not self._require_step_image:
            return []
        loose = [
            ContractError(
                step=step.id,
                message=f"Image '{image}' isn't pinned by digest: use `name@sha256:<digest>`.",
            )
            for step in wf.steps
            for image in [(step.run.image if step.run else None) or None]
            if image and "@sha256:" not in image
        ]
        if wf.image and "@sha256:" not in wf.image:
            loose.append(
                ContractError(
                    step=None,
                    message=f"Image '{wf.image}' isn't pinned by digest: use `name@sha256:<digest>`.",
                )
            )
        return loose + [
            ContractError(
                step=step.id,
                message=(
                    f"Step '{step.id}' runs commands but names no image: add `image:` to the step (or the workflow), pinned with "
                    "a digest (for example "
                    "`image: python:3.12-slim@sha256:<64 hex digits>`)"
                ),
            )
            for step in wf.steps
            if step.run is not None
            and step.run.command is not None
            and not step.run.image
            and not wf.image
            and not step.run.default_image()
        ]

    def step_folder_files(self, stem: str) -> dict[str, str]:
        """The workflow's own files as saved, relative to its folder: where its
        `uses:` steps find their `step.yaml`."""
        from civex.workflows.step_folders import relative_files
        from civex.workflows.workspace import read_folder

        return relative_files(stem, read_folder(self._dir.parent, stem))

    def check(self, content: str, stem: str | None = None) -> WorkflowDef:
        """Everything `validate` checks but the file name: what a workflow that
        isn't saved yet must pass before it is tried. With the workflow's `stem`
        its `uses:` steps are also checked against the step folders it has
        saved; without, only the form of each `uses:` is."""
        try:
            wf = parse_workflow(content)
        except (NeedsNewerCivex, WorkflowUpgradeError) as e:
            raise ValidationError(str(e))
        except Exception as e:
            raise ValidationError(f"Invalid workflow YAML: {e}")

        errors = validate_workflow_contracts(wf, BUILTINS)
        # A `uses:` step is checked as the `run:` step it stands for.
        found = resolve_uses(
            wf,
            self.step_folder_files(stem) if stem else None,
            self._step_source,
        )
        errors += [ContractError(step=i, message=m) for i, m in found.errors]
        errors += self.lookup_errors(found.wf)
        errors += self.children_errors(found.wf)
        errors += self.image_errors(found.wf)

        try:
            topological_sort(wf.steps, virtual_ids={INPUT_STEP_ID})
        except ValueError as e:
            # Unresolvable-reference messages are already reported, per
            # input/step, by validate_workflow_contracts above -- only a
            # cycle is genuinely new information here.
            if "dependency cycle" in str(e):
                errors.append(ContractError(step=None, message=str(e)))

        if errors:
            raise WorkflowValidationError(
                [{"step": e.step, "message": e.message} for e in errors]
            )
        return wf

    def version_of(self, stem: str) -> int | None:
        """The library version a workflow is (a host); None for a file."""
        return None

    def script_version_of(self, path: str) -> int | None:
        return None

    def pin_images(self, content: str) -> str:
        """`content` with each image a person typed turned into the pinned
        reference the host runs (`Project.image_resolver`); a host that doesn't
        require pins, or has no resolver, gets it back as it was. An image that
        can't be found is a ValidationError, here, never at run time.

        A `file:` step that runs in its language's default image
        (`workflows.languages`) gets that image written in, so the version
        saved keeps the digest it was saved with when civex's defaults move on."""
        if not self._require_step_image:
            return content
        try:
            wf = parse_workflow(content)
        except Exception:  # noqa: BLE001 - validate says what is wrong with it
            return content
        if not wf.image:
            for step in wf.steps:
                default = step.run.default_image() if step.run else None
                if default and step.run and not step.run.image:
                    try:
                        content = write_step_image(content, step.id, default)
                    except ValueError as e:
                        raise ValidationError(str(e)) from e
        if self._image_resolver is None:
            return content
        images = {wf.image} | {s.run.image for s in wf.steps if s.run}
        for image in sorted(i for i in images if i and "@sha256:" not in i):
            try:
                pinned = self._image_resolver(image)
            except LookupError as e:
                raise ValidationError(f"Couldn't find image {image}") from e

            def replace(m: re.Match[str], pinned: str = pinned) -> str:
                return m.group(1) + pinned

            content = re.sub(
                rf"(image:\s*['\"]?){re.escape(image)}(?=['\"\s,}}]|$)",
                replace,
                content,
            )
        return content

    def save(
        self, stem: str, content: str, base_version: int | None = None
    ) -> tuple[Path, WorkflowDef]:
        content = self.pin_images(content)
        wf = self.validate(stem, content)
        path = self._dir / f"{stem}.yaml"
        # Written for older steps: saved as the steps it now uses.
        path.write_text(upgrade_text(content)[0], encoding="utf-8")
        return path, wf

    def set_enabled(
        self, stem: str, enabled: bool, base_version: int | None = None
    ) -> tuple[Path, WorkflowDef, str]:
        """Switch a workflow's triggers on or off, changing only its `enabled:`
        line (`definition.set_enabled_text`). Checked like any save, so a
        workflow that no longer matches its plugins can't be switched on."""
        path, _, content = self.get(stem)
        changed = set_enabled_text(content, enabled)
        wf = self.check(changed, stem)
        path.write_text(changed, encoding="utf-8")
        return path, wf, changed

    def delete(self, stem: str, force: bool = False) -> None:
        path = self.find_path(stem)
        if path is None:
            raise NotFoundError(f"Workflow '{stem}' not found")
        if not force:
            try:
                workflow_name = load_workflow(path).name
            except Exception:
                workflow_name = stem
            active = self._active_job_counter(workflow_name)
            if active:
                raise ValidationError(
                    f"Workflow '{stem}' has {active} pending/running job(s). "
                    "Wait for them to finish, or use force=true to delete anyway "
                    "(those jobs will fail when they run)."
                )
        path.unlink()
