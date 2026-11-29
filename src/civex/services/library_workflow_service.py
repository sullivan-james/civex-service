"""Workflows kept in the project's library, for a host with no project folder.

`WorkflowService` reads and writes `_civex/workflows` and the step scripts
beside it. A host (a service holding many projects) has no such folder, so
`WORKFLOW_LIBRARY` (`domain/features.py`) swaps in this service: every save of
a workflow or a script is a new version in the project's own library, and
nothing is read from or written to a folder. The library keeps every version,
so what the host runs is always a version that was saved, and an older one can
be read back.

The paths it returns are never files: they only carry the name (`stem`,
`name`) that the routes show.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.library import SCRIPT, WORKFLOW, LibraryItemDTO, content_problem
from civex.domain.library import name_problem
from civex.services.workflow_service import WorkflowService
from civex.workflows.definition import WorkflowDef, parse_workflow, set_enabled_text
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

    def _text(self, stem: str) -> str | None:
        try:
            return self.library.item(WORKFLOW, stem).content
        except NotFoundError:
            return None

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

    def _store(self, stem: str, content: str) -> None:
        self.library.accept(None, [LibraryItemDTO.of(WORKFLOW, stem, content)])

    def save(self, stem: str, content: str) -> tuple[Path, WorkflowDef]:
        wf = self.validate(stem, content)
        self._store(stem, upgrade_text(content)[0])
        return self._named(stem), wf

    def set_enabled(self, stem: str, enabled: bool) -> tuple[Path, WorkflowDef, str]:
        path, _, content = self.get(stem)
        changed = set_enabled_text(content, enabled)
        wf = self.check(changed)
        self._store(stem, changed)
        return path, wf, changed

    def delete(self, stem: str, force: bool = False) -> None:
        path, wf, _ = self.get(stem)
        if not force:
            active = self._active_job_counter(wf.name)
            if active:
                raise ValidationError(
                    f"Workflow '{stem}' has {active} pending/running job(s). "
                    "Wait for them to finish, or use force=true to delete anyway "
                    "(those jobs will fail when they run)."
                )
        self.library.withdraw(None, WORKFLOW, stem)

    def read_script(self, path: str) -> str | None:
        problem = name_problem(SCRIPT, path)
        if problem:
            raise ValidationError(problem)
        found = self.library.script_text(path)
        return found[0] if found else None

    def write_script(self, path: str, content: str) -> None:
        problem = name_problem(SCRIPT, path) or content_problem(SCRIPT, path, content)
        if problem:
            raise ValidationError(problem)
        self.library.accept(None, [LibraryItemDTO.of(SCRIPT, path, content)])
