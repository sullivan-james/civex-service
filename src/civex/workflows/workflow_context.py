from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from civex.domain.dtos import DatasetDTO, FieldDTO, FileRef, RecordDTO, SchemaDTO
from civex.domain.exceptions import DuplicateRecordError, ValidationError
from civex.domain.file_refs import without_file_locations
from civex.workflows.may_change import NotInMayChange, field_ops
from civex.workflows.progress import RUNS

if TYPE_CHECKING:
    from civex.context import AppContext


@dataclass
class StepResult:
    """What one step produced: its `outputs` by name, any `logs`, and an
    `error` envelope for a step that reports one instead of raising."""

    outputs: dict[str, Any] = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)
    error: Any | None = None


@dataclass
class WorkflowContext:
    """Standard CRUD across the non-administrative data areas a plugin
    actually works with (records, files) plus read access to the structural
    ones a plugin needs to introspect (schemas, collections) — schema/
    collection *writes* stay out of this surface; changing the shape of the
    data model is an administrative action, not something a workflow step
    does.

    Every operation's *target* (the record/dataset/schema being read,
    updated, or deleted) is an explicit argument — none of them special-case
    "the record that triggered this workflow." `.record`/`.dataset` are
    still plain fields for in-process code that wants to read the trigger
    record directly (most built-ins do), but a plugin that wants to *write*
    to it goes through the same `update_record(record_id, data)` as it
    would for any other record — `get_context_record()`/
    `get_context_dataset()` are how it gets that id in the first place, and
    are the *only* way an out-of-process plugin (civex-plugin-sdk's `Ctx`,
    which deliberately has no `.record`/`.dataset` fields at all) can learn
    what triggered it.

    `create_record`'s `context_record_id` is the one deliberate exception:
    when omitted it defaults to the trigger record, because "usually a
    workflow is run from a particular record and creates children of it" is
    the overwhelmingly common case (4 of the 11 built-ins were each
    independently re-deriving this exact default before it lived here). It's
    deliberately *not* called `parent_record_id`, even though it's the value
    that ends up in `RecordDTO.parent_record_id` when the target schema
    declares one — not every create_record call creates a child record (a
    flat schema just ignores it), so the parameter is named for what it
    always is (a record providing default context) rather than what it
    sometimes becomes (a parent link). This is safe rather than magic --
    record_svc.add() already ignores `parent_record_id` entirely for a
    schema that doesn't declare a parent, so the default can never attach an
    unwanted relationship, only supply the one you'd almost always want when
    it's actually needed."""

    # None for work that is not for one record (a table brought in at the top of
    # a collection): `get_context_record`/`get_context_dataset` then say so.
    record: RecordDTO | None
    dataset: DatasetDTO | None
    _app_ctx: "AppContext"
    job_depth: int = 0
    # Which run this is, so a record it saves can say, on any run that save
    # triggers, which run and workflow started it.
    job_id: str | None = None
    workflow_name: str | None = None
    # Records this workflow run has created or updated so far, in touch
    # order -- the job's audit trail of what it did to the data (surfaced on
    # WorkflowJobDTO.affected_records). Keyed by record id so a record
    # touched more than once in one run (e.g. created, then corrected by a
    # later step) appears once, with its most recent action.
    affected_records: list[dict[str, Any]] = field(default_factory=list)
    # Writes the run attempted that a uniqueness policy refused, since the last
    # step finished (see take_duplicates). A step that skips such a row and
    # carries on would otherwise leave no trace of *which* record it collided
    # with; the executor adds these to that step's outputs.
    duplicates: list[dict[str, Any]] = field(default_factory=list)
    # The run's folder (`executor.run` makes it and removes it when the run
    # ends): files a plugin asks for, and values too large to send inline, are
    # kept here for every step of the run.
    run_dir: Path | None = None
    # What the run's code steps would change, until its Apply step writes it
    # (`workflows.pending`).
    pending: Any = field(default_factory=lambda: _new_pending())
    # Asked, when the run ends and before its folder goes, to keep the artifacts the
    # run's jobs left (`workflows.artifacts`): given the store folder, only when
    # it holds any. None: they go with the run folder.
    keep_artifacts: Callable[[Path], None] | None = None
    # Every record of a batch run (`batch: true` workflows), the anchor
    # `record` first; None for a run of one record.
    batch: list[RecordDTO] | None = None
    # Who runs the steps that are programs (`workflows.step_contract`); None:
    # the project's `step_runner`, else a `LocalStepRunner`.
    step_runner: Any = None
    # The workflow's `needs.capabilities` (None: not declared), which `run:`
    # steps need for what is live or destructive (`step_find.find_allowed`,
    # deleting records): nothing is granted when it isn't declared.
    capabilities: list[str] | None = None
    # The workflow's `may_change`, which every write asks first
    # (`workflows.may_change.ChangeGate`); None outside a run: not held to one.
    gate: Any = None
    # The step whose changes are being saved, named in a refusal.
    saving_step: str | None = None
    # Time spent saving what the steps proposed (the run's last phase).
    saving_seconds: float = 0.0
    # Told how far that save has got as it goes (`progress.SaveProgress`): a
    # host keeps it where its run page reads it. None: nobody is told.
    on_saving: Callable[[dict[str, Any]], None] | None = None
    # Where this run is: "server" for a host. A run on a server never falls back
    # to running program steps on the machine it happens to be in.
    place: str = "device"
    # A trial's scope (`AppContext.validation_scope`), and whether the run has
    # written anything yet (a record, a file): with nothing written, a step that
    # waits on something outside lets the transaction go meanwhile.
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

    @contextmanager
    def idle_connection(self) -> Iterator[None]:
        """Around a step's wait on something outside civex (a host's step
        runner): in a trial that has written nothing, no transaction is open
        during it; otherwise nothing changes."""
        if self.trial_scope is None or self.wrote:
            yield
            return
        with self.trial_scope.paused():
            yield

    def _note_affected(self, dto: RecordDTO, action: str) -> None:
        self.wrote = True
        # Only the record's id and schema, never its name: a name is worked out
        # from the record when someone looks (`RecordService.labels`), so a
        # rename or a change of name template shows in old runs too, instead of
        # a copy taken now going stale in the run's history.
        # Found by record, not by walking the list: a run that saves tens of
        # thousands of records would otherwise spend its time here.
        at = self._affected_at.get(str(dto.id), -1)
        if 0 <= at < len(self.affected_records) and (
            self.affected_records[at]["record_id"] == str(dto.id)
        ):
            self.affected_records[at]["action"] = action
            return
        entry = {
            "record_id": str(dto.id),
            "schema_name": dto.schema_name,
            "action": action,
        }
        self._affected_at[str(dto.id)] = len(self.affected_records)
        self.affected_records.append(entry)

    def get_context_record(self) -> RecordDTO:
        if self.record is None:
            raise ValidationError("This work is not for one record.")
        return self.record

    def get_context_dataset(self) -> DatasetDTO:
        if self.dataset is None:
            raise ValidationError("This work is not for one collection.")
        return self.dataset

    def get_file(self, sha256: str) -> bytes:
        return self._app_ctx.file_svc.retrieve(sha256)

    def store_file(self, data: bytes, filename: str) -> FileRef:
        self.wrote = True
        return self._app_ctx.file_svc.store_bytes(
            data, filename, str(self.get_context_dataset().id)
        )

    def store_path(self, path: Path, filename: str) -> FileRef:
        self.wrote = True
        """Store the file at `path` (read in chunks, never whole) in the run's
        collection, named `filename`."""
        return self._app_ctx.file_svc.store(
            path, str(self.get_context_dataset().id), filename=filename
        )

    def store_folder(
        self, folder: str, pattern: str = "*", subfolders: bool = False
    ) -> dict[str, Any]:
        self.wrote = True
        """Store the files of a folder on this computer in the run's collection,
        the host reading them from disk itself (nothing is uploaded). A file
        whose content is already stored is not copied again. Says how far it
        has got as it goes. Only where the host offers reading folders
        (`features.SERVER_PATH_IMPORT`: never on a hub). Returns
        `{"files": [FileRef dicts], "stored": n, "already_stored": n}`."""
        from civex.domain import features
        from civex.domain.exceptions import FeatureUnavailableError, ValidationError

        if not features.enabled(self._app_ctx.features, features.SERVER_PATH_IMPORT):
            raise FeatureUnavailableError(features.SERVER_PATH_IMPORT)
        root = Path(folder).expanduser()
        if not root.is_absolute() or not root.is_dir():
            raise ValidationError(f"'{folder}' is not a folder on this computer.")
        pattern = pattern or "*"
        if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            raise ValidationError("The file filter must stay inside the folder.")
        matches = root.rglob(pattern) if subfolders else root.glob(pattern)
        real_root = root.resolve()
        paths = sorted(
            p
            for p in matches
            if p.is_file()
            and p.resolve().is_relative_to(real_root)
            and not any(part.startswith(".") for part in p.relative_to(root).parts)
        )
        refs: list[dict[str, Any]] = []
        new = 0
        for number, path in enumerate(paths, start=1):
            self.progress(number - 1, len(paths), f"Reading {path.name}")
            ref, stored = self._app_ctx.file_svc.store_unless_stored(
                path, str(self.get_context_dataset().id)
            )
            refs.append(ref.to_dict())
            new += stored
        self.progress(len(paths), len(paths), "")
        return {"files": refs, "stored": new, "already_stored": len(refs) - new}

    @property
    def workflow_folder(self) -> str | None:
        """The workflow as its files are kept: its file stem, which names its folder
        (`steps/<stem>/`) and its library item. A run knows the workflow by its
        `name:`, which need not be the stem."""
        if self._folder is None and self.workflow_name:
            self._folder = self._app_ctx.workflow_svc.stem_of(self.workflow_name)
        return self._folder

    def workspace_files(self) -> dict[str, str]:
        """The workflow's own files, `{path under _civex: text}`: those of its
        folder (`steps/<workflow>/`), checked out into each step's working
        directory (`workflows.workspace`). On a machine, what is in that folder
        here; on a host with no project folder, what the workflow was published
        with. Steps being tried that are not saved yet win."""
        from civex.domain.features import workflows_in_library
        from civex.domain.library import workflow_folder
        from civex.workflows.workspace import read_folder

        name = self.workflow_folder
        files: dict[str, str] = {}
        if name:
            if workflows_in_library(self._app_ctx.project.features):
                files = self._app_ctx.library_svc.workflow_files(name)
            else:
                files = read_folder(self._app_ctx.config.civex_dir, name)
            prefix = workflow_folder(name)
            files.update(
                {p: t for p, t in self.script_overrides.items() if p.startswith(prefix)}
            )
        return files

    def workspace_binaries(self) -> dict[str, dict[str, Any]]:
        """The workflow's own files that are not text (a JAR, a model), `{path under
        _civex: {size, sha256}}` where a library keeps them (a host: fetched by hash)
        or `{size, source}` where they are plain files in the folder (a machine)."""
        from civex.domain.features import workflows_in_library
        from civex.workflows.workspace import read_folder_binaries

        name = self.workflow_folder
        if not name:
            return {}
        if workflows_in_library(self._app_ctx.project.features):
            return self._app_ctx.library_svc.workflow_binaries(name)
        return read_folder_binaries(self._app_ctx.config.civex_dir, name)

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

    @property
    def _cause(self) -> dict[str, Any] | None:
        if self.job_id is None:
            return None
        return {"job_id": self.job_id, "workflow": self.workflow_name}

    def _note_duplicate(self, e: DuplicateRecordError) -> None:
        self.duplicates.append(
            {
                "message": str(e),
                "fields": e.fields,
                "existing_record_id": e.existing_id,
                "existing_record": e.existing_name,
            }
        )

    def progress(
        self, done: float, total: float | None = None, message: str = ""
    ) -> None:
        """Say how far the step running now has got (the status bar shows it
        while the run lasts; `civex.workflows.progress`). A context with no
        run (`job_id` None) shows it nowhere."""
        if self.job_id is not None:
            RUNS.report(self.job_id, done, total, message)

    def take_duplicates(self) -> list[dict[str, Any]]:
        """The refused writes noted since the last call, clearing the list."""
        taken, self.duplicates = self.duplicates, []
        return taken

    def _collection_of(self, dto: RecordDTO) -> str | None:
        if dto.dataset_name:
            return dto.dataset_name
        try:
            return self._app_ctx.collection_svc.get_by_id(dto.dataset_id).name
        except Exception:  # noqa: BLE001 - gone: no collection to name
            return None

    def _fields_of(self, kind: str | None) -> dict[str, FieldDTO]:
        if not kind:
            return {}
        try:
            return {f.name: f for f in self.schema_fields(kind)}
        except Exception:  # noqa: BLE001 - an unknown kind: no types to read
            return {}

    def _let_through(
        self,
        record: Any,
        collection: str | None,
        kind: str | None,
        before: dict[str, Any],
        after: dict[str, Any],
    ) -> dict[str, Any]:
        """`after` with every field change the gate refuses put back as in
        `before` (fields `after` leaves out are being cleared)."""
        fields = self._fields_of(kind)
        out = dict(after)
        for name in set(before) | set(after):
            old, new = before.get(name), after.get(name)
            if old == new:
                continue
            f = fields.get(name)
            dtype = f.dtype if f is not None else None
            label = f.display_name if f is not None else name
            ok = all(
                self.gate.check(
                    record, collection, kind, op, name, label, self.saving_step
                )
                for op in field_ops(dtype, old, new)
            )
            if not ok:
                if name in before:
                    out[name] = old
                else:
                    out.pop(name, None)
        return out

    def update_record(self, record_id: str, data: dict[str, Any]) -> RecordDTO:
        if self.gate is not None:
            current = self._app_ctx.record_svc.get(record_id)
            before = without_file_locations(current.data or {})
            data = self._let_through(
                current,
                self._collection_of(current),
                current.schema_name,
                before,
                without_file_locations(data),
            )
            if data == before:
                return current
            self.gate.ops.append(
                {
                    "op": "set",
                    "record": self.gate.ref(record_id),
                    "fields": {
                        k: data.get(k)
                        for k in set(before) | set(data)
                        if before.get(k) != data.get(k)
                    },
                }
            )
        try:
            dto = self._app_ctx.record_svc.update(
                record_id, data, _job_depth=self.job_depth + 1, _cause=self._cause
            )
        except DuplicateRecordError as e:
            self._note_duplicate(e)
            raise
        self._note_affected(dto, "updated")
        return dto

    def patch_record(self, record_id: str, fields: dict[str, Any]) -> RecordDTO:
        """Change only `fields` on a record; every other field stays exactly as it
        is *now*.

        `update_record` replaces a record's whole data with what it is given, so
        a plugin that passes only the fields it knows about erases the rest (a
        table with a few columns would wipe the file and every computed value on
        the records it matches). Almost every plugin wants this instead: it reads
        the record fresh, so a change an earlier step made isn't undone by a stale
        copy, and it writes nothing at all when the fields already hold these
        values, so a run that changes nothing leaves no history and triggers
        nothing. An absent value is simply not in `fields`; it never clears
        anything.
        """
        current, data = self._app_ctx.record_svc.patched_data(record_id, fields)
        if self.gate is not None and self.gate.by_proposal:
            held = without_file_locations(current.data or {})
            collection = self._collection_of(current)
            for name, value in without_file_locations(fields).items():
                if held.get(name) == value:
                    self.gate.unchanged(collection, current.schema_name, name)
        if data is None:
            return current  # nothing to change: not touched, so not "affected"
        return self.update_record(record_id, data)

    def create_record(
        self,
        dataset_name: str,
        schema_name: str,
        data: dict[str, Any],
        context_record_id: str | None = None,
    ) -> RecordDTO:
        parent = context_record_id or (str(self.record.id) if self.record else None)
        if self.gate is not None:
            if not self.gate.check(
                None, dataset_name, schema_name, "add", step=self.saving_step
            ):
                raise NotInMayChange(
                    self.gate.refused[-1]["reason"]
                    if self.gate.refused
                    else "this workflow may not add records here"
                )
        try:
            dto = self._app_ctx.record_svc.add(
                dataset_name,
                schema_name,
                data,
                parent_record_id=parent,
                _job_depth=self.job_depth + 1,
                _cause=self._cause,
            )
        except DuplicateRecordError as e:
            self._note_duplicate(e)
            raise
        if self.gate is not None:
            self.gate.ops.append(
                {
                    "op": "create",
                    "collection": dataset_name,
                    "kind": schema_name,
                    "fields": without_file_locations(data),
                    "parent": self.gate.ref(parent) if parent else None,
                    "ref": self.gate.made(str(dto.id)),
                }
            )
        self._note_affected(dto, "created")
        return dto

    def get_record(self, record_id: str) -> RecordDTO:
        return self._app_ctx.record_svc.get(record_id)

    def get_records(self, record_ids: list[str]) -> list[RecordDTO]:
        """These live records, in a fixed number of queries."""
        return self._app_ctx.record_svc.get_many(record_ids)

    def find_records(
        self,
        dataset_name: str,
        schema_name: str | None = None,
        parent_record_id: str | None = None,
        filters: list[str] | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
        filter_tree: dict[str, Any] | None = None,
    ) -> list[RecordDTO]:
        return self._app_ctx.record_svc.find(
            dataset_name,
            schema_name=schema_name,
            parent_record_id=parent_record_id,
            filters=filters,
            filter_tree=filter_tree,
            search=search,
            limit=limit,
            offset=offset,
        )

    def stream_children(
        self,
        parent_id: str,
        schema_name: str,
        filter_tree: dict[str, Any] | None = None,
        page_size: int = 500,
    ) -> Iterator[list[RecordDTO]]:
        """The records of `schema_name` directly under a record, a page at a
        time (never all in memory)."""
        from civex.domain.query import RecordQuery

        return self._app_ctx.record_svc.stream_records(
            RecordQuery(
                schema=schema_name,
                parent_record_id=parent_id,
                filter_tree=filter_tree,
            ),
            page_size=page_size,
        )

    def may_delete(self, record_id: str) -> bool:
        """Whether deleting `record_id` would get through the gate (nothing
        noted)."""
        if self.gate is None or self.gate.observe:
            return True
        try:
            dto = self._app_ctx.record_svc.get(record_id)
        except Exception:
            return True  # the delete itself says what is wrong
        return self.gate.allows(self._collection_of(dto), dto.schema_name, "delete")

    def delete_record(self, record_id: str) -> None:
        dto = self._app_ctx.record_svc.get(record_id)
        if self.gate is not None:
            if not self.gate.check(
                dto,
                self._collection_of(dto),
                dto.schema_name,
                "delete",
                step=self.saving_step,
            ):
                raise NotInMayChange(self.gate.refused[-1]["reason"])
            self.gate.ops.append({"op": "delete", "record": self.gate.ref(record_id)})
        self._app_ctx.record_svc.delete(record_id)
        self._note_affected(dto, "deleted")

    def get_schema(self, name: str) -> SchemaDTO:
        return self._app_ctx.schema_svc.get(name)

    def schema_fields(self, name: str) -> list[FieldDTO]:
        """The live fields of records of `name`: its own, then inherited."""
        svc = self._app_ctx.schema_svc
        return [rf.field for rf in svc.collect_fields(svc.get(name))]

    def list_schemas(self) -> list[SchemaDTO]:
        return self._app_ctx.schema_svc.list_all()

    def get_collection(self, name: str) -> DatasetDTO:
        return self._app_ctx.collection_svc.get(name)

    def list_collections(self) -> list[DatasetDTO]:
        return self._app_ctx.collection_svc.list_all()


def _new_pending() -> Any:
    from civex.workflows.pending import Pending

    return Pending()
