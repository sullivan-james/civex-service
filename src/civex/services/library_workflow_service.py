"""Workflows kept in the project's library, for a host with no project folder.

`WorkflowService` reads and writes `_civex/workflows` and the step scripts
beside it. A host (a service holding many projects) has no such folder, so
`WORKFLOW_LIBRARY` (`domain/features.py`) swaps in this service: every save of
a workflow or a file of its folder is a new version of the workflow in the
project's own library, and nothing is read from or written to a folder. Which
version runs, and whether it is on, is chosen (`LibraryService.use_version`):
a save here makes the saved version the one that runs; a version a device
publishes waits in the library until a person uses it. Every read here is of
the version that runs and the files it was saved with.

The paths it returns are never files: they only carry the name (`stem`,
`name`) that the routes show.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from civex.domain.exceptions import NotFoundError, StaleVersionError, ValidationError
from civex.domain.library import (
    SCRIPT,
    SCRIPT_FOLDER,
    WORKFLOW,
    LibraryItemDTO,
    content_problem,
)
from civex.domain.library import binary_name_problem, name_problem
from civex.services.workflow_service import WorkflowService
from civex.workflows.definition import (
    WorkflowDef,
    first_problem,
    parse_workflow,
    set_enabled_text,
)
from civex.workflows.upgrades import NeedsNewerCivex, WorkflowUpgradeError, upgrade_text

if TYPE_CHECKING:
    from civex.services.library_service import LibraryService


class LibraryWorkflowService(WorkflowService):
    #: The project's library, set once the context has built it.
    library: LibraryService

    @staticmethod
    def _named(stem: str) -> Path:
        return Path(f"{stem}.yaml")

    def _stems(self) -> list[str]:
        return sorted(i.name for i in self.library.listing() if i.kind == WORKFLOW)

    def _raw(self, stem: str) -> LibraryItemDTO | None:
        """The version of `stem` that runs, its text as saved."""
        return self.library.running_item(stem)

    def _text(self, stem: str) -> str | None:
        """The text of the version that runs, on or off as chosen here."""
        found = self.library.running_text(stem)
        return found[0] if found else None

    def list_defs(self) -> list[tuple[Path, WorkflowDef]]:
        out = []
        for stem in self._stems():
            try:
                out.append((self._named(stem), parse_workflow(self._text(stem) or "")))
            except (NeedsNewerCivex, WorkflowUpgradeError, ValueError):
                continue
            except Exception:  # not one this civex reads: left out, as a file is
                continue
        return out

    def unreadable(self) -> list[tuple[Path, str]]:
        out = []
        for stem in self._stems():
            text = self._text(stem)
            if text is None:
                continue
            try:
                parse_workflow(text)
            except Exception as e:
                out.append((self._named(stem), first_problem(e)))
        return out

    def read_anyway(self, stem: str) -> tuple[Path, str]:
        text = self._text(stem)
        if text is None:
            raise NotFoundError(f"Workflow '{stem}' not found")
        return self._named(stem), text

    def find_by_name(self, name: str) -> WorkflowDef | None:
        for path, wf in self.list_defs():
            if wf.name == name or path.stem == name:
                return wf
        return None

    def find_path(self, stem: str) -> Path | None:
        return self._named(stem) if self._text(stem) is not None else None

    def get(self, stem: str) -> tuple[Path, WorkflowDef, str]:
        text = self._text(stem)
        if text is None:
            raise NotFoundError(f"Workflow '{stem}' not found")
        try:
            wf = parse_workflow(text)
        except NeedsNewerCivex as e:
            raise ValidationError(str(e))
        except Exception as e:
            raise ValidationError(f"Invalid workflow YAML: {e}")
        return self._named(stem), wf, text

    def list_raw(self) -> list[dict[str, Any]]:
        return [
            {"filename": f"{stem}.yaml", "content": self._text(stem) or ""}
            for stem in self._stems()
        ]

    def version_of(self, stem: str) -> int | None:
        """The version that runs: what an edit is made from."""
        found = self._raw(stem)
        return found.version if found else None

    def script_version_of(self, path: str) -> int | None:
        """The version of a file the editor shows: the one the version that
        runs was saved with, for a file of a workflow's folder."""
        stem = self._workflow_of(path)
        if stem is not None:
            return self.library.running_pins(stem).get(f"script:{path}")
        found = self.library.script_text(path)
        return found[1] if found else None

    @staticmethod
    def _expect(what: str, newest: int | None, base_version: int | None) -> None:
        """A save made from `base_version` is refused when something newer has
        been saved since (0 stands for "there was none")."""
        if base_version is not None and (newest or 0) != base_version:
            raise StaleVersionError(
                f"{what} was saved again (version {newest or 0}) since you opened "
                f"it (version {base_version}). Reload it, then make your change "
                "again."
            )

    def _store(
        self,
        stem: str,
        content: str,
        base_version: int | None = None,
        files: list[LibraryItemDTO] | None = None,
        pins: dict[str, int] | None = None,
    ) -> None:
        """Save `content` (and `files` of its folder) as a new version of
        `stem`, with the files the version that runs was saved with (or
        `pins`), and make it the one that runs."""
        running = self.library.running(stem)
        self._expect(f"'{stem}'", self.version_of(stem), base_version)
        if pins is None and running is not None:
            pins = self.library.running_pins(stem)
        saved = self.library.accept(
            None,
            [*(files or []), LibraryItemDTO.of(WORKFLOW, stem, content)],
            latest=True,
            base_pins=pins,
        )
        version = next(i.version for i in saved.items if i.kind == WORKFLOW)
        enabled = None
        if running is None:
            try:
                enabled = parse_workflow(content).enabled
            except Exception:  # noqa: BLE001 - checked before it was stored
                enabled = False
        self.library.use_version(stem, version, self.library.author(), enabled)

    def _workflow_of(self, path: str) -> str | None:
        """The workflow whose folder holds `path` (`steps/<workflow>/...`),
        when it has a version."""
        parts = path.split("/")
        if len(parts) < 3 or parts[0] != SCRIPT_FOLDER:
            return None
        return parts[1] if self._raw(parts[1]) is not None else None

    def _repin(
        self, path: str, version: int | None, file: LibraryItemDTO | None = None
    ) -> None:
        """The workflow of `path` gets a new version that runs, with `path` at
        `version` (or `file`, saved with it; neither: without it) and every
        other file as it was."""
        stem = self._workflow_of(path)
        if stem is None:
            if file is not None:
                self.library.accept(None, [file], latest=True)
            return
        raw = self._raw(stem)
        assert raw is not None
        pins = self.library.running_pins(stem)
        pins.pop(f"script:{path}", None)
        if version is not None:
            pins[f"script:{path}"] = version
        self._store(stem, raw.content or "", files=[file] if file else None, pins=pins)

    def save(
        self, stem: str, content: str, base_version: int | None = None
    ) -> tuple[Path, WorkflowDef]:
        content = self.pin_images(content)
        wf = self.validate(stem, content)
        self._store(stem, upgrade_text(content)[0], base_version)
        # Its `enabled:` line, as saved, says whether it is on.
        self.library.set_on(stem, wf.enabled, self.library.author())
        return self._named(stem), wf

    def set_enabled(
        self, stem: str, enabled: bool, base_version: int | None = None
    ) -> tuple[Path, WorkflowDef, str]:
        path, _, content = self.get(stem)
        changed = set_enabled_text(content, enabled)
        wf = self.check(changed, stem)
        self._expect(f"'{stem}'", self.version_of(stem), base_version)
        self.library.set_on(stem, enabled, self.library.author())
        return path, wf, changed

    def use_version(self, stem: str, version: int) -> None:
        """Make another saved version the one that runs."""
        self.library.use_version(stem, version, self.library.author())

    def delete(self, stem: str, force: bool = False) -> None:
        path, wf, text = self.get(stem)
        if not force:
            active = self._active_job_counter(wf.name)
            if active:
                raise ValidationError(
                    f"Workflow '{stem}' has {active} pending/running job(s). "
                    "Wait for them to finish, or use force=true to delete anyway "
                    "(those jobs will fail when they run)."
                )
        # Every version of the workflow goes, and so do the files of its own
        # folder, which no other workflow has: nothing is left in the library to
        # find or fill it.
        self.library.withdraw(None, WORKFLOW, stem)
        for own in [
            *self.library.workflow_file_names(stem),
            *self.library.workflow_binaries(stem),
        ]:
            self.library.withdraw(None, SCRIPT, own)

    def list_files(self, stem: str) -> list[str]:
        return self.library.running_file_names(stem)

    def read_script(self, path: str) -> str | None:
        problem = name_problem(SCRIPT, path)
        if problem:
            raise ValidationError(problem)
        stem = self._workflow_of(path)
        if stem is not None and f"script:{path}" not in self.library.running_pins(stem):
            return None
        found = self.library.script_text(path, stem)
        return found[0] if found else None

    def delete_script(self, path: str) -> None:
        problem = binary_name_problem(path)
        if problem:
            raise ValidationError(problem)
        if self.library.file_version(path) is None:
            raise NotFoundError(f"There is no file '{path}'.")
        if self._workflow_of(path) is None:
            self.library.withdraw(None, SCRIPT, path)
            return
        # A new version without it: the versions before keep it.
        self._repin(path, None)

    def list_binaries(self, stem: str) -> list[dict[str, Any]]:
        """The workflow's files that are not editable text: `{path, size, version}`."""
        return [
            {"path": p, "size": i["size"], "version": i["version"]}
            for p, i in sorted(self.library.workflow_binaries(stem).items())
        ]

    async def write_file(
        self,
        path: str,
        chunks: Any,
        declared: int | None = None,
        base_version: int | None = None,
    ) -> dict[str, Any]:
        """Save a file of the workflow's folder from a stream (`LibraryService.put_file`):
        text or not by what it holds."""
        saved = await self.library.put_file(path, chunks, declared, base_version)
        if saved.binary:
            self._repin(path, saved.version)
        return {
            "path": path,
            "binary": saved.binary,
            "size": saved.size,
            "version": saved.version,
        }

    def open_file(self, path: str) -> tuple[str, int, Any]:
        """`(filename, size, chunks)` of a file of the workflow's folder, for a download."""
        problem = binary_name_problem(path)
        if problem:
            raise ValidationError(problem)
        try:
            found, chunks = self.library.open_file(path)
        except NotFoundError:
            raise NotFoundError(f"There is no file '{path}'.")
        return path.rsplit("/", 1)[-1], found.size, chunks

    def write_script(
        self, path: str, content: str, base_version: int | None = None
    ) -> None:
        problem = name_problem(SCRIPT, path) or content_problem(SCRIPT, path, content)
        if problem:
            raise ValidationError(problem)
        self._expect(f"'{path}'", self.script_version_of(path), base_version)
        self._repin(path, None, LibraryItemDTO.of(SCRIPT, path, content))
