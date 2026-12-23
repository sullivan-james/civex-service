"""What a run is about and what it may do to the project.

One object for the whole run: its records, what its Saves will write
(`pending`) and have written (`changes`, `affected_records`), and the lookups
it answered (`lookups`). `patch_record` and `create_record` are the only ways a
run changes a record, both through `RecordService`; only Save
(`builtins.rows`) and the approval of a run held for review
(`workflows.review`) call them.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from civex.domain.dtos import DatasetDTO, FieldDTO, FileRef, RecordDTO, SchemaDTO
from civex.domain.exceptions import ValidationError
from civex.domain.file_refs import without_file_locations
from civex.workflows.pending import Changes, Pending

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.workflows.ports import Port


@dataclass
class WorkflowContext:
    # The first of the run's records (all of them in `batch`) and its
    # collection; None for a run about no record.
    record: RecordDTO | None
    dataset: DatasetDTO | None
    _app_ctx: "AppContext"
    job_depth: int = 0
    # Which run this is, so a record it saves can say, on any run that save
    # triggers, which run and workflow started it.
    job_id: str | None = None
    workflow_name: str | None = None
    # Records this run has created or changed, in touch order, each once with
    # its most recent action: `WorkflowJobDTO.affected_records`.
    affected_records: list[dict[str, Any]] = field(default_factory=list)
    # The run's folder (`executor.run` makes it and removes it when the run ends).
    run_dir: Path | None = None
    # Every record of a run of several, the anchor `record` first.
    batch: list[RecordDTO] | None = None
    # Who runs the steps' tasks (`workflows.contract.StepRunner`); None:
    # the project's `step_runner`, else a `LocalStepRunner`.
    step_runner: Any = None
    # What the run's Save steps will save when it ends, and what that did.
    pending: Pending = field(default_factory=Pending)
    changes: Changes = field(default_factory=Changes)
    # Whether the run ended holding its changes for review: nothing was saved.
    held: bool = False
    # The outputs the run keeps for people to download (`keep_port`).
    kept: list[dict[str, Any]] = field(default_factory=list)
    # What the running step has asked the project (`step_find.note_lookup`).
    lookups: list[dict[str, Any]] = field(default_factory=list)
    more_lookups: int = 0
    # Files a trial's step needs that are only on the server this project
    # follows: a trial downloads nothing (`remote_files`).
    files_not_here: list[dict[str, Any]] = field(default_factory=list)
    # Told how far the save has got as it goes (`progress.SaveProgress`): a
    # host keeps it where its run page reads it.
    on_saving: Callable[[dict[str, Any]], None] | None = None
    # Where this run is: "server" for a host. A run on a server never falls back
    # to running program steps on the machine it happens to be in.
    place: str = "device"
    # A trial's scope (`AppContext.validation_scope`), and whether anything was
    # written in it before the run (a record made up for the trial): if so the
    # transaction must be held while a step waits.
    trial_scope: Any = None
    wrote: bool = False
    # Step scripts being tried that are not saved yet (`{path under _civex:
    # text}`), which win over the files and the library.
    script_overrides: dict[str, str] = field(default_factory=dict)
    _affected_at: dict[str, int] = field(default_factory=dict, init=False, repr=False)
    _folder: str | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        # However the record was built, a workflow sees a file's identity, not
        # where it happens to be stored this moment (see without_file_locations).
        if self.record is not None:
            self.record = dataclasses.replace(
                self.record, data=without_file_locations(self.record.data)
            )

    @property
    def records(self) -> list[RecordDTO]:
        """Every record the run is about."""
        return self.batch or ([self.record] if self.record is not None else [])

    def let_go(self) -> None:
        """End the transaction the run's reads opened: a run holds none while
        its steps run, and each read of the project sees it as it is then.
        Nothing the run changes is written before its end, so there is nothing
        to keep back. In a trial the scope decides (`idle_connection`)."""
        if self.trial_scope is None:
            self._app_ctx.commit()

    @contextmanager
    def idle_connection(self, held: bool = False) -> Iterator[None]:
        """Around a step: no transaction is open while it runs, except where
        the step itself reads the project (`held`) or in a trial that has
        written something, which could not be seen afterwards."""
        self.let_go()
        if held or self.trial_scope is None or self.wrote:
            yield
            return
        with self.trial_scope.paused():
            yield

    # -- changing records ---------------------------------------------------

    @property
    def _cause(self) -> dict[str, Any] | None:
        if self.job_id is None:
            return None
        return {"job_id": self.job_id, "workflow": self.workflow_name}

    def _note_affected(self, dto: RecordDTO, action: str) -> None:
        # Only the record's id and schema, never its name: a name is worked out
        # from the record when someone looks (`RecordService.labels`).
        rid = str(dto.id)
        seen, at = self.affected_records, self._affected_at.get(rid)
        if at is not None and at < len(seen) and seen[at]["record_id"] == rid:
            seen[at]["action"] = action
            return
        self._affected_at[rid] = len(seen)
        seen.append(
            {"record_id": rid, "schema_name": dto.schema_name, "action": action}
        )

    def patch_record(self, record_id: str, fields: dict[str, Any]) -> RecordDTO:
        """Change only `fields` on a record; every other field stays exactly as
        it is *now*. Fields that already hold these values are not written: a
        run that changes nothing leaves no history and starts nothing."""
        svc = self._app_ctx.record_svc
        given = without_file_locations(fields)
        current, data = svc.patched_data(record_id, given)
        held = without_file_locations(current.data or {})
        dto = current
        if data is not None:
            dto = svc.update(
                record_id, data, _job_depth=self.job_depth + 1, _cause=self._cause
            )
            self._note_affected(dto, "updated")
        self.changes.set(  # once accepted: a refused change is none
            record_id,
            current.dataset_name,
            current.schema_name,
            {k: v for k, v in given.items() if held.get(k) != v},
            [k for k, v in given.items() if held.get(k) == v],
        )
        return dto

    def create_record(
        self,
        dataset_name: str,
        schema_name: str,
        data: dict[str, Any],
        parent_record_id: str | None = None,
    ) -> RecordDTO:
        dto = self._app_ctx.record_svc.add(
            dataset_name,
            schema_name,
            data,
            parent_record_id=parent_record_id or None,
            _job_depth=self.job_depth + 1,
            _cause=self._cause,
        )
        self.changes.create(
            str(dto.id),
            dataset_name,
            schema_name,
            without_file_locations(data),
            parent_record_id or None,
        )
        self._note_affected(dto, "created")
        return dto

    # -- reading ------------------------------------------------------------

    def get_records(self, record_ids: list[str]) -> list[RecordDTO]:
        """These live records, in a fixed number of queries."""
        return self._app_ctx.record_svc.get_many(record_ids)

    def find_records(
        self,
        dataset_name: str,
        schema_name: str,
        parent_record_id: str | None,
        filter_tree: dict[str, Any],
        limit: int,
        offset: int = 0,
    ) -> list[RecordDTO]:
        return self._app_ctx.record_svc.find(
            dataset_name,
            schema_name=schema_name,
            parent_record_id=parent_record_id,
            filter_tree=filter_tree,
            limit=limit,
            offset=offset,
        )

    def get_collection(self, name: str) -> DatasetDTO:
        return self._app_ctx.collection_svc.get(name)

    def get_schema(self, name: str) -> SchemaDTO:
        return self._app_ctx.schema_svc.get(name)

    def schema_fields(self, name: str) -> list[FieldDTO]:
        """The live fields of records of `name`: its own, then inherited."""
        svc = self._app_ctx.schema_svc
        return [rf.field for rf in svc.collect_fields(svc.get(name))]

    # -- files --------------------------------------------------------------

    @property
    def workflow_folder(self) -> str | None:
        """The workflow as its files are kept: its file stem, which names its folder
        (`steps/<stem>/`) and its library item. A run knows the workflow by its
        `name:`, which need not be the stem."""
        if self._folder is None and self.workflow_name:
            self._folder = self._app_ctx.workflow_svc.stem_of(self.workflow_name)
        return self._folder

    def folder_files(
        self, name: str | None
    ) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
        """The files of the folder `steps/<name>/` (a workflow's own, or a shared
        step's), which its steps are given (`workspace.checked_out`): the text
        ones, `{path under _civex: text}`, and the others, `{path: {size,
        sha256}}` where a library keeps them (a host: fetched by hash) or
        `{size, source}` where they are plain files here. On a machine, what is
        in that folder; on a host with no project folder, what was published.
        Files being tried that are not saved yet win."""
        from civex.domain.features import workflows_in_library
        from civex.domain.library import workflow_folder
        from civex.workflows.workspace import read_folder, read_folder_binaries

        if not name:
            return {}, {}
        if workflows_in_library(self._app_ctx.project.features):
            library = self._app_ctx.library_svc
            files = library.workflow_files(name)
            binaries = library.workflow_binaries(name)
        else:
            civex_dir = self._app_ctx.config.civex_dir
            files = read_folder(civex_dir, name)
            binaries = read_folder_binaries(civex_dir, name)
        prefix = workflow_folder(name)
        tried = {p: t for p, t in self.script_overrides.items() if p.startswith(prefix)}
        files.update(tried)
        return files, {p: b for p, b in binaries.items() if p not in tried}

    def has_file(self, sha256: str) -> bool:
        """Whether this project's store holds the file's bytes."""
        return bool(self._app_ctx.file_svc.exists(sha256))

    @property
    def follows_server(self) -> bool:
        """Whether a file missing here may be on the server this project
        follows (a device synced to one; never a host)."""
        return bool(self._app_ctx.sync_svc.fetches_files)

    def copy_file(self, sha256: str, dest: Path) -> None:
        """Write a stored file's bytes to `dest`, a chunk at a time."""
        with open(dest, "wb") as out:
            for chunk in self._app_ctx.file_svc.stream(sha256):
                out.write(chunk)

    def keep_file(
        self,
        sha256: str,
        filename: str,
        collection: str,
        path: Callable[[str], Path],
    ) -> FileRef:
        """The stored file `sha256`, named `filename`: the one the project
        already holds, else the file at `path(sha256)` stored now, for
        `collection`."""
        files = self._app_ctx.file_svc
        held = files.held_ref(sha256, filename)
        if held is not None:
            return held
        where = str(self._app_ctx.collection_svc.get(collection).id)
        return files.store(path(sha256), where, filename=filename)

    def keep_port(self, step: str, port: Port, path: Callable[[str], Path]) -> None:
        """Keep `port`, which `step` gave, with the run (`keep: true`): its
        files are stored now, whatever becomes of the run after."""
        files = self._app_ctx.file_svc
        where = str(self.dataset.id) if self.dataset is not None else None
        kept = []
        for f in port.files:
            _, inside, rest = f.path.partition("/")
            name = rest if inside else port.name + Path(f.path).suffix
            if files.held_ref(f.sha256, name) is None:
                files.store(path(f.sha256), where, filename=Path(name).name)
            kept.append({"filename": name, "sha256": f.sha256, "size": f.size})
        self.kept.append(
            {"step": step, "port": port.name, "kind": port.kind, "files": kept}
        )
        self.let_go()


def one_kind(records: list[RecordDTO]) -> str:
    """The kind of record a run is about, or ValidationError."""
    kinds = {r.schema_name for r in records}
    if not kinds:
        raise ValidationError("This run is about no record: choose the kind of record.")
    if len(kinds) > 1:
        raise ValidationError("This run is about several kinds of record: choose one.")
    return kinds.pop()
