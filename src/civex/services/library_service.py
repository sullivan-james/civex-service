"""Sharing workflows through the authority's library.

`domain/library.py` says why this is publish-and-install rather than sync. Two
halves, in one service so both read the same rules:

* **The authority's side** (`accept`, `listing`, `item`, `withdraw`): what the
  peer API calls for a device, and what this computer calls when it is the
  authority (`who=None`). It never runs what it holds: a workflow is parsed as
  YAML (aliases refused, so a small file can't expand into a huge one) and
  none of it is written where civex would load it.
* **Any computer's side** (`browse`, `show`, `publish`, `plan_install`,
  `install`, `unpublish`): the same calls whether the library is this
  project's own (serving) or the authority's (following one), so the authority
  installs from its library exactly as a device does.

**Versions.** Every publish of new text is the next version, and every version
is kept. A workflow version pins the versions of its own folder's files it was
published with. Any version can be installed (a rollback is installing an
earlier one).

Installing is the one moment something from elsewhere becomes part of this
computer, so `plan_install` says first what would be written, who published it
and what starts the workflow by itself, and `install` refuses anything the plan
blocks. A workflow may bring code: the commands its steps run and the files of
its own folder. The plan names every one, for the person to say whether they
trust it, and only the versions the workflow was published with are written.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import yaml

from civex.config import Config
from civex.domain.exceptions import NotAllowedError, NotFoundError, ValidationError
from civex.domain.library import (
    ABSENT,
    ALL,
    DIFFERENT,
    MAX_BUNDLE,
    MAX_VERSIONS,
    MAX_WORKFLOW_FILES,
    OFF,
    OLDER,
    SCRIPT,
    SCRIPT_FOLDER,
    SAME,
    WORKFLOW,
    InstallFile,
    InstallPlan,
    InstallStep,
    LibraryItemDTO,
    PublishResult,
    binary_name_problem,
    content_problem,
    here_status,
    local_version,
    name_problem,
    sha256_of,
    workflow_folder,
)
from civex.domain.sync import Principal, SyncError, SyncTransport
from civex.repositories.protocols import LibraryRepository, SyncRepository
from civex.services.workflow_files import Limits, open_upload, whole
from civex.services.workflow_service import WorkflowService
from civex.workflows.definition import (
    WorkflowDef,
    commands_in_text,
    name_in_text,
    set_enabled_text,
    strip_enabled_text,
    trigger_summaries,
)
from civex.workflows.definition import parse_workflow as parse_workflow_text


class _Library(Protocol):
    """Where this project's library is: its own, or its authority's."""

    def listing(self) -> list[LibraryItemDTO]: ...
    def item(
        self, kind: str, name: str, version: int | None = None
    ) -> LibraryItemDTO: ...
    def publish(self, items: list[LibraryItemDTO]) -> PublishResult: ...
    def put_blob(self, path: Path, sha256: str, size: int) -> None: ...
    def open_blob(self, sha256: str) -> Any: ...
    def withdraw(
        self, kind: str, name: str, version: int | None, force: bool
    ) -> None: ...


def parse_workflow(name: str, content: str) -> WorkflowDef:
    """A shared workflow's text as a definition, without loading anything it
    names. YAML aliases are refused: a few lines of them can expand into
    gigabytes, and a workflow has no use for them."""
    try:
        for event in yaml.parse(content):
            if isinstance(event, yaml.AliasEvent):
                raise ValidationError(
                    f"{name}.yaml uses YAML aliases (*name): a shared workflow can't"
                )
        return parse_workflow_text(content)
    except ValidationError:
        raise
    except Exception as e:
        raise ValidationError(f"{name}.yaml is not a workflow: {e}")


_MB = 1024 * 1024


def _hash_file(path: Path) -> str:
    """The SHA-256 of a file, read a piece at a time."""
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


_SHA = re.compile(r"^[0-9a-f]{64}$")
KEEP_EDITED = 50  # versions of one item an editor's saves leave in the library


class LibraryService:
    def __init__(
        self,
        repo: LibraryRepository,
        sync_repo: SyncRepository,
        config: Config,
        workflow_svc: WorkflowService,
        transport: Callable[[], SyncTransport],
        author: Callable[[], str | None],
    ) -> None:
        self._repo = repo
        self._sync = sync_repo
        self._config = config
        self._workflows = workflow_svc
        self._transport = transport
        self._author = author
        #: The project's `FileService`, set by the context: where the bytes of a file
        #: that is not text are kept (by hash). None: this library takes text only.
        self.files: Any

    # ==================================================================
    # The authority's side
    # ==================================================================

    def listing(self) -> list[LibraryItemDTO]:
        """The newest version of everything, each with its history."""
        return self._repo.latest()

    def item(self, kind: str, name: str, version: int | None = None) -> LibraryItemDTO:
        found = self._repo.get(kind, name, version)
        if found is None:
            which = f" version {version}" if version is not None else ""
            raise NotFoundError(f"The library has no {kind} called '{name}'{which}")
        return found

    def accept(
        self,
        who: Principal | None,
        items: list[LibraryItemDTO],
        latest: bool = False,
        by_person: bool = False,
        base_pins: dict[str, int] | None = None,
    ) -> PublishResult:
        """Take a publish: every item, or none of them. `who` is the device
        that sent it, or None for this computer (the authority's own person,
        who may always publish). `latest`: a save in the editor, where text
        equal to an older version is still the newest save, and the oldest
        versions of what is saved are dropped so editing never fills the
        library (`KEEP_EDITED`). `by_person`: a host has already checked the
        person the device acts for, so the device's own allowance is not asked.
        `base_pins`: a save in a host's editor, made from the version that
        runs: its workflow keeps those files, with the ones saved here (else
        a workflow keeps the newest file of each path in its folder)."""
        if who is not None:
            self._may_publish(who, items, by_person)
        if not items:
            raise ValidationError("Nothing to publish")
        if len(items) > MAX_BUNDLE:
            raise ValidationError(
                f"At most {MAX_BUNDLE} files can be published at once"
            )
        keys = [(i.kind, i.name) for i in items]
        if len(set(keys)) != len(keys):
            raise ValidationError("The same file is in the publish twice")
        read = [self._read_item(i, items) for i in items]
        workflows = [i for i in read if i.kind == WORKFLOW]
        scripts = [i for i in read if i.kind == SCRIPT]

        if latest:
            for i in read:
                self._repo.prune(
                    i.kind,
                    i.name,
                    KEEP_EDITED - 1,
                    self._repo.pinned_scripts(i.name)
                    if i.kind == SCRIPT
                    else self._running_versions(i.name),
                )
        if self._repo.count() + len(read) > MAX_VERSIONS:
            raise ValidationError(f"The library is full ({MAX_VERSIONS} versions)")

        by = who.name if who is not None else self._author()
        stored: list[LibraryItemDTO] = []
        warnings: list[str] = []
        script_versions: dict[str, int] = {}
        for script in scripts:
            script.published_by = by
            saved_script = self._repo.add(script, latest)[0]
            script_versions[script.name] = saved_script.version
            stored.append(saved_script)
        for wf in workflows:
            wf.published_by = by
            wf.pins = {}
            if base_pins is not None:
                wf.pins = dict(base_pins)
                for path, saved_v in script_versions.items():
                    if path.startswith(workflow_folder(wf.name)):
                        wf.pins[f"script:{path}"] = saved_v
                stored.append(self._repo.add(wf, latest)[0])
                continue
            # The versions of its own folder's files (its workspace) it was
            # published with, so what runs is what was saved together with it
            # (`script:<path>`).
            for path in self.workflow_all_file_names(wf.name):
                version = script_versions.get(path)
                if version is None:
                    newest = self._repo.get(SCRIPT, path)
                    version = newest.version if newest else None
                if version is not None:
                    wf.pins[f"script:{path}"] = version
            stored.append(self._repo.add(wf, latest)[0])
        return PublishResult(stored, warnings)

    def withdraw(
        self,
        who: Principal | None,
        kind: str,
        name: str,
        version: int | None = None,
        force: bool = False,
        by_person: bool = False,
    ) -> None:
        """Take one version, or every version, out of the library.
        `by_person` as for `accept`. The version of a workflow that runs (or a
        file it was saved with) stays: use another version first."""
        if who is not None and not by_person and not self._device_may_publish(who):
            raise NotAllowedError(
                "This device may not change the library: the server's admin can "
                "allow it (civex sync device allow-publish)"
            )
        self.item(kind, name, version)
        if version is not None and kind == WORKFLOW:
            if version in self._running_versions(name):
                raise ValidationError(
                    f"Version {version} of '{name}' is the one that runs. Use "
                    "another version first."
                )
        if version is not None and kind == SCRIPT:
            for wf, r in self._repo.all_running().items():
                got = self._repo.get(WORKFLOW, wf, r["version"])
                if got and (got.pins or {}).get(f"script:{name}") == version:
                    raise ValidationError(
                        f"Version {version} of '{name}' is used by the version "
                        f"of '{wf}' that runs. Use another version first."
                    )
        self._repo.remove(kind, name, version)
        if version is None and kind == WORKFLOW:
            self._repo.forget_running(name)

    # ==================================================================
    # Which version runs (a host that keeps workflows in its library)
    # ==================================================================

    def author(self) -> str | None:
        """Who is saving here: the person signed in, as the library names them."""
        return self._author()

    def _running_versions(self, name: str) -> set[int]:
        r = self._repo.running(name)
        return {r["version"]} if r else set()

    def running(self, name: str) -> dict[str, Any] | None:
        """`{version, enabled, changed_by, changed_at}` of `name`, or None."""
        return self._repo.running(name)

    def running_item(self, name: str) -> LibraryItemDTO | None:
        """The version of workflow `name` that runs, with its text (the newest
        when none was chosen: a library a host never ran)."""
        r = self._repo.running(name)
        if r is not None:
            found = self._repo.get(WORKFLOW, name, r["version"])
            if found is not None:
                return found
        return self._repo.get(WORKFLOW, name)

    def running_text(self, name: str) -> tuple[str, int] | None:
        """`(text, version)` of the version of `name` that runs, its
        `enabled:` line saying whether it is on here."""
        found = self.running_item(name)
        if found is None:
            return None
        r = self._repo.running(name)
        text = found.content or ""
        if r is not None:
            from civex.workflows.definition import set_enabled_text

            try:
                text = set_enabled_text(text, r["enabled"])
            except Exception:  # noqa: BLE001 - the text says why when read
                pass
        return text, found.version

    def running_pins(self, name: str) -> dict[str, int]:
        found = self.running_item(name)
        return dict(found.pins or {}) if found else {}

    def use_version(
        self,
        name: str,
        version: int,
        by: str | None,
        enabled: bool | None = None,
    ) -> None:
        """Make `version` of workflow `name` the one that runs (and, given
        `enabled`, switch it on or off), each change kept in its History."""
        self.item(WORKFLOW, name, version)
        r = self._repo.running(name)
        was = r["version"] if r else None
        on = r["enabled"] if r else False
        if enabled is not None:
            new_on = enabled
        else:
            new_on = on
        if was == version and new_on == on and r is not None:
            return
        self._repo.set_running(name, version, new_on, by)
        if was != version:
            self._repo.add_change(name, "version", was, version, by)
        if r is not None and new_on != on:
            self._repo.add_change(name, "on" if new_on else "off", None, None, by)

    def set_on(self, name: str, enabled: bool, by: str | None) -> None:
        """Switch the version that runs on or off."""
        found = self.running_item(name)
        if found is None:
            raise NotFoundError(f"Workflow '{name}' not found")
        r = self._repo.running(name)
        if r is None:
            self._repo.set_running(name, found.version, enabled, by)
            self._repo.add_change(name, "on" if enabled else "off", None, None, by)
            return
        if r["enabled"] == enabled:
            return
        self._repo.set_running(name, r["version"], enabled, by)
        self._repo.add_change(name, "on" if enabled else "off", None, None, by)

    def adopt(self, name: str, by: str | None) -> None:
        """A workflow new to this host (a device published it): it is
        installed, off, on the version just stored. One it has already is
        left as it runs: the new version waits for a person to use it."""
        if self._repo.running(name) is not None:
            return
        found = self._repo.get(WORKFLOW, name)
        if found is None:
            return
        self._repo.set_running(name, found.version, False, by)
        self._repo.add_change(name, "version", None, found.version, by)

    def history(self, name: str) -> dict[str, Any]:
        """A workflow's History: `versions` (`{version, by, at}`, newest
        first), `changes` (what runs, changed), `running` and `newest`."""
        newest = self.item(WORKFLOW, name)
        r = self._repo.running(name)
        return {
            "versions": [
                {
                    "version": h["version"],
                    "by": h.get("published_by"),
                    "at": h.get("published_at"),
                }
                for h in newest.history
            ],
            "changes": self._repo.changes(name),
            "running": r["version"] if r else newest.version,
            "enabled": r["enabled"] if r else None,
            "newest": newest.version,
        }

    def version_files(
        self, name: str, version: int
    ) -> tuple[str, list[LibraryItemDTO]]:
        """`(text, files)` of one version of workflow `name`: its text as
        saved and the files of its folder it was saved with."""
        wf = self.item(WORKFLOW, name, version)
        prefix = workflow_folder(name)
        files = []
        for key, v in sorted((wf.pins or {}).items()):
            path = key.removeprefix("script:")
            if key.startswith("script:") and path.startswith(prefix):
                got = self._repo.get(SCRIPT, path, v)
                if got is not None:
                    files.append(got)
        return wf.content or "", files

    def changes(self, name: str) -> list[dict[str, Any]]:
        """What runs, changed: `{kind, from_version, to_version, by, at}`,
        newest first."""
        return self._repo.changes(name)

    def _may_publish(
        self, who: Principal, items: list[LibraryItemDTO], by_person: bool = False
    ) -> None:
        mode = self._config.sync.library
        if mode == OFF:
            raise NotAllowedError("This server doesn't take shared workflows")
        if not by_person and not self._device_may_publish(who):
            raise NotAllowedError(
                f"The device '{who.name}' may not publish to this server's library: "
                "its admin can allow it (civex sync device allow-publish)"
            )
        if mode != ALL and any(i.kind == SCRIPT for i in items):
            raise NotAllowedError(
                "This server takes shared workflows but not the code that goes "
                "with them: its admin can allow it (civex sync authority library all)"
            )

    def _device_may_publish(self, who: Principal) -> bool:
        device = self._sync.get_device(who.token_id)
        return bool(device and not device.revoked_at and device.may_publish)

    def _read_item(
        self, item: LibraryItemDTO, batch: list[LibraryItemDTO]
    ) -> LibraryItemDTO:
        return self._read_binary(item, batch) if item.binary else self._read(item)

    def _binary_total(
        self, workflow_prefix: str, except_name: str | None = None
    ) -> int:
        """Bytes of the files of that workflow's folder that are not text, as the
        library holds them now (newest version of each)."""
        return sum(
            i.size
            for i in self._repo.latest()
            if i.kind == SCRIPT
            and i.binary
            and i.name.startswith(workflow_prefix)
            and i.name != except_name
        )

    def limits(self, path: str) -> Limits:
        """What an upload to `path` may be: `[workflows] max_file_mb` for one file,
        `max_files_mb` for the workflow's together (less its other files)."""
        wf = self._config.workflows
        folder = "/".join(path.split("/")[:2]) + "/"
        return Limits(
            file=wf.max_file_mb * _MB,
            room=max(0, wf.max_files_mb * _MB - self._binary_total(folder, path)),
            total=wf.max_files_mb * _MB,
        )

    def _read_binary(
        self, item: LibraryItemDTO, batch: list[LibraryItemDTO]
    ) -> LibraryItemDTO:
        """A file that is not text, as the authority keeps it: its path, hash and size,
        with the bytes already in the object store (put there first, by hash)."""
        problem = (
            binary_name_problem(item.name)
            if item.kind == SCRIPT
            else ("Only a file of a workflow's folder can be binary")
        )
        if problem is None and not _SHA.match(item.sha256 or ""):
            problem = f"{item.name} came without a hash"
        if problem is None:
            problem = self.limits(item.name).problem(item.size)
        if problem is None and not self.files.exists(item.sha256):
            problem = f"{item.name}'s bytes have not been uploaded yet"
        if problem is None and (self.files.size_of(item.sha256) or 0) != item.size:
            problem = f"{item.name} arrived damaged (its size doesn't match)"
        if problem:
            raise ValidationError(problem)
        return LibraryItemDTO.of_binary(item.name, item.sha256, item.size)

    async def put_file(
        self,
        path: str,
        chunks: Any,
        declared: int | None = None,
        base_version: int | None = None,
    ) -> LibraryItemDTO:
        """Save a file in a workflow's folder from a stream of chunks: editable text (a
        script, by its name and size) or, by what it holds, a file that is not text, whose
        bytes go in the object store by hash and are never held whole. The library
        item holds path, hash and size."""
        problem = binary_name_problem(path)
        if problem:
            raise ValidationError(problem)
        limits = self.limits(path)
        opened = await open_upload(chunks, limits, declared)
        text_name = name_problem(SCRIPT, path) is None
        if opened.rest is None and not opened.binary and text_name:
            text = opened.head.decode("utf-8")
            self._workflows.write_script(path, text, base_version)  # type: ignore[attr-defined]
            return self.item(SCRIPT, path)
        self._expect_version(path, base_version)
        ref = await self.files.store_for_library(
            whole(opened, limits, declared), path.rsplit("/", 1)[-1], size_hint=declared
        )
        if opened.seen[0] != ref.size:
            raise ValidationError(f"{path} arrived damaged (its size doesn't match)")
        saved = self.accept(
            None, [LibraryItemDTO.of_binary(path, ref.sha256, ref.size)], latest=True
        )
        return saved.items[0]

    def _expect_version(self, path: str, base_version: int | None) -> None:
        if base_version is None:
            return
        newest = self._repo.get(SCRIPT, path)
        have = newest.version if newest else 0
        if have != base_version:
            from civex.domain.exceptions import StaleVersionError

            raise StaleVersionError(
                f"'{path}' was saved again (version {have}) since you opened it "
                f"(version {base_version}). Reload it, then make your change again."
            )

    def file_version(self, path: str) -> int | None:
        """The newest version of any file of a workflow's folder (text or not)."""
        found = self._repo.get(SCRIPT, path)
        return found.version if found else None

    def workflow_binaries(self, workflow: str) -> dict[str, dict[str, Any]]:
        """`{path under _civex: {size, sha256, version}}` of the workflow's files that
        are not text, as the version that runs was saved with them: what a
        host's runner fetches by hash."""
        return {
            i.name: {"size": i.size, "sha256": i.sha256, "version": i.version}
            for i in self._pinned_files(workflow)
            if i.binary
        }

    def open_file(self, path: str) -> tuple[LibraryItemDTO, Any]:
        """A file of a workflow's folder with an iterator of its bytes (the store's
        own chunks for one that is not text; never the whole file in memory)."""
        found = self.item(SCRIPT, path)
        if found.binary:
            # Found now, while there is a connection: the bytes are read once
            # the request's database session is closed.
            return found, self.files.open_stream(found.sha256)
        return found, iter([(found.content or "").encode("utf-8")])

    def _read(self, item: LibraryItemDTO) -> LibraryItemDTO:
        """An item as the authority keeps it: checked, its details worked out
        from its text alone."""
        problem = name_problem(item.kind, item.name)
        content = item.content
        if problem is None and not isinstance(content, str):
            problem = f"{item.filename} came without its text"
        if problem is None:
            assert content is not None
            problem = content_problem(item.kind, item.name, content)
        if problem is None and sha256_of(content or "") != item.sha256:
            problem = f"{item.filename} arrived damaged (its hash doesn't match)"
        if problem:
            raise ValidationError(problem)
        assert content is not None
        out = LibraryItemDTO.of(item.kind, item.name, content)
        if item.kind == SCRIPT:
            pass  # text: nothing to read from it, and nothing runs here
        else:
            wf = parse_workflow(item.name, content)
            out.title = wf.name[:200]
            out.description = wf.description
            out.triggers = trigger_summaries(wf)
            out.shared_sha256 = sha256_of(strip_enabled_text(content))
        return out

    # ==================================================================
    # Any computer's side
    # ==================================================================

    def _library(self) -> _Library:
        if self._config.sync.serve:
            return _Own(self)
        if self._config.sync.remote:
            return _Theirs(self._transport())
        raise ValidationError(
            "There is no library to share with: workflows are shared "
            "through a server. Connect to one, or serve this project."
        )

    def sharing(self) -> bool:
        """Whether this project has a library to share with."""
        return bool(self._config.sync.serve or self._config.sync.remote)

    def browse(self) -> list[LibraryItemDTO]:
        """The newest version of everything in the library, with where each
        stands here (which version this computer has, if any)."""
        # A script is part of the workflow that runs it, not an item to pick.
        items = [i for i in self._library().listing() if i.kind != SCRIPT]
        for i in items:
            local = self._local_text(i.kind, i.name)
            i.local_version = local_version(i.history, local)
            i.here = here_status(i.version, i.history, local)
        return items

    def show(self, kind: str, name: str, version: int | None = None) -> LibraryItemDTO:
        """One version with its text, so a person can read it first."""
        found = self._library().item(kind, name, version)
        local = self._local_text(kind, name)
        found.local_version = local_version(found.history, local)
        found.here = here_status(found.version, found.history, local)
        return found

    def publish(self, kind: str, name: str) -> PublishResult:
        """Publish a workflow from this computer, with the files of its own
        folder."""
        problem = name_problem(kind, name)
        if problem:
            raise ValidationError(problem)
        path = self._workflows.find_path(name)
        if path is None:
            raise NotFoundError(f"There is no workflow '{name}' here")
        content = path.read_text(encoding="utf-8")
        self._workflows.validate(name, content)  # it works here first
        content = strip_enabled_text(content)
        items = [LibraryItemDTO.of(WORKFLOW, name, content)]
        items += self._local_workflow_files(name, items)
        library = self._library()
        for item in items:
            if (
                item.binary
            ):  # the bytes first, by hash (the authority checks they are there)
                library.put_blob(
                    self._config.civex_dir / item.name, item.sha256, item.size
                )
        return library.publish(items)

    def _local_workflow_files(
        self, name: str, taken: list[LibraryItemDTO]
    ) -> list[LibraryItemDTO]:
        """The text files of the workflow's own folder here (`steps/<name>/`),
        as library items, so a host can check them out for its steps."""
        from civex.workflows.workspace import read_folder

        have = {i.name for i in taken}
        found = read_folder(self._config.civex_dir, name)
        if len(found) > MAX_WORKFLOW_FILES:
            raise ValidationError(
                f"The workflow's folder holds more than {MAX_WORKFLOW_FILES} files"
            )
        items: list[LibraryItemDTO] = []
        for path, text in found.items():
            problem = name_problem(SCRIPT, path)
            if problem:
                raise ValidationError(
                    f"The workflow's file '{path}' can't be published: {problem}"
                )
            if path not in have:
                items.append(LibraryItemDTO.of(SCRIPT, path, text))
        from civex.workflows.workspace import read_folder_binaries

        for path, info in read_folder_binaries(self._config.civex_dir, name).items():
            problem = binary_name_problem(path)
            if problem:
                raise ValidationError(
                    f"The workflow's file '{path}' can't be published: {problem}"
                )
            items.append(
                LibraryItemDTO.of_binary(
                    path, _hash_file(Path(info["source"])), info["size"]
                )
            )
        return items

    def script_text(
        self, path: str, workflow: str | None = None
    ) -> tuple[str, int] | None:
        """`(text, version)` of the script published to this project's own
        library at `path`, or None: what a host with no project folder runs a
        workspace file from. With `workflow`, the version that workflow's
        version that runs was saved with (its pin), else the newest script."""
        pinned = None
        if workflow:
            pinned = self.running_pins(workflow).get(f"script:{path}")
        found = (self._repo.get(SCRIPT, path, pinned) if pinned else None) or (
            self._repo.get(SCRIPT, path)
        )
        if found is not None and found.binary:
            return None  # not text: it has no text to show
        return (found.content or "", found.version) if found else None

    def workflow_file_names(self, workflow: str) -> list[str]:
        """The library paths of the workflow's own files (its folder)."""
        prefix = workflow_folder(workflow)
        return sorted(
            i.name
            for i in self._repo.latest()
            if i.kind == SCRIPT and i.name.startswith(prefix) and not i.binary
        )

    def workflow_all_file_names(self, workflow: str) -> list[str]:
        """The library paths of the workflow's own files of every kind (its folder)."""
        prefix = workflow_folder(workflow)
        return sorted(
            i.name
            for i in self._repo.latest()
            if i.kind == SCRIPT and i.name.startswith(prefix)
        )

    def _pinned_files(self, workflow: str) -> list[LibraryItemDTO]:
        """The files of its own folder the version of `workflow` that runs was
        saved with, each at its pinned version."""
        prefix = workflow_folder(workflow)
        if self.running_item(workflow) is None:
            # No workflow saved yet (a script written first): its folder as it is.
            return sorted(
                (
                    i
                    for i in self._repo.latest()
                    if i.kind == SCRIPT and i.name.startswith(prefix)
                ),
                key=lambda i: i.name,
            )
        out = []
        for key, version in sorted(self.running_pins(workflow).items()):
            path = key.removeprefix("script:")
            if not key.startswith("script:") or not path.startswith(prefix):
                continue
            got = self._repo.get(SCRIPT, path, version)
            if got is not None:
                out.append(got)
        return out

    def running_file_names(self, workflow: str) -> list[str]:
        """The text files of the version of `workflow` that runs."""
        return [i.name for i in self._pinned_files(workflow) if not i.binary]

    def workflow_files(self, workflow: str) -> dict[str, str]:
        """`{path under _civex: text}` of the workflow's own files as the
        version that runs was saved with them (what its editor shows): what a
        host with no project folder checks out for its steps."""
        return {
            i.name: i.content or ""
            for i in self._pinned_files(workflow)
            if not i.binary
        }

    def unpublish(
        self, kind: str, name: str, version: int | None = None, force: bool = False
    ) -> None:
        self._library().withdraw(kind, name, version, force)

    def plan_install(
        self,
        kind: str,
        name: str,
        version: int | None = None,
        replace: bool = False,
        force: bool = False,
    ) -> InstallPlan:
        """What installing (a version of) an item would write here, and what
        stops it. Runs nothing."""
        return self._plan(kind, name, version, replace, force)[0]

    def install(
        self,
        kind: str,
        name: str,
        version: int | None = None,
        replace: bool = False,
        force: bool = False,
    ) -> InstallPlan:
        """Write a library item into this project: a workflow, installed off,
        with the files of its own folder."""
        plan, texts = self._plan(kind, name, version, replace, force)
        if plan.blocked:
            raise ValidationError(" ".join(plan.blocked))
        changing = [s for s in plan.steps if s.here != SAME]
        for step in changing:
            item, content = step.item, texts[(step.item.kind, step.item.name)]
            if item.kind == WORKFLOW:
                # Installed off: what someone else published starts nothing by
                # itself until the person here turns it on. The lookups it makes
                # are checked against what they may read, force or not.
                try:
                    content = set_enabled_text(content, False)
                except Exception as e:
                    raise ValidationError(
                        f"{item.filename} can't be installed switched off: {e}"
                    ) from e
                old = self._workflows.find_path(item.name)
                if force:
                    self._write_workflow(item.name, content)
                else:
                    self._workflows.save(item.name, content)
                if old is not None and old.suffix == ".yml":
                    old.unlink()  # replaced by the .yaml just written
                self._install_files(plan.files)
        return plan

    def _folder_files(
        self, workflow: LibraryItemDTO, replace: bool, plan: InstallPlan
    ) -> None:
        """The files of a workflow's own folder, at the versions it was published
        with (`pins`), into `plan`: a file here is the person's, kept unless
        `replace`."""
        prefix = workflow_folder(workflow.name)
        library = {
            i.name: i
            for i in self._library().listing()
            if i.kind == SCRIPT and i.name.startswith(prefix)
        }
        pins = {
            key.removeprefix("script:"): version
            for key, version in sorted(workflow.pins.items())
            if key.startswith("script:")
        }
        for name in sorted(library.keys() - pins.keys()):
            plan.warnings.append(
                f"{name} is not installed: it was published apart from this version."
            )
        for name, version in pins.items():
            target = self._file_target(name, prefix)
            if target is None:
                plan.blocked.append(f"'{name}' can't be written here.")
                continue
            item = library.get(name)
            versions = {int(h["version"]): h for h in item.history} if item else {}
            wanted = versions.get(version)
            if wanted is None:
                plan.blocked.append(
                    f"{name} v{version} is no longer in the library: publish the "
                    "workflow again."
                )
                continue
            sha = str(wanted.get("sha256") or "")
            here = ABSENT
            if target.exists():
                local = _file_sha(target)
                here = (
                    SAME
                    if local == sha
                    else OLDER
                    if any(
                        v < version and h.get("sha256") == local
                        for v, h in versions.items()
                    )
                    else DIFFERENT
                )
            keep = here in (OLDER, DIFFERENT) and not replace
            if keep:
                plan.warnings.append(
                    f"{name} is different here and stays: replace it to get v{version}."
                )
            plan.files.append(
                InstallFile(name, version, sha, wanted.get("published_by"), here, keep)
            )

    def _file_target(self, name: str, prefix: str) -> Path | None:
        """Where a workflow's file goes, or None when that isn't in its folder."""
        base = self._config.civex_dir.resolve()
        target = (base / name).resolve()
        if (
            binary_name_problem(name)
            or not name.startswith(prefix)
            or not target.is_relative_to(base / SCRIPT_FOLDER)
        ):
            return None
        return target

    def _install_files(self, files: list[InstallFile]) -> None:
        """Write what the plan named: those versions, with those hashes."""
        for file in files:
            if file.keep or file.here == SAME:
                continue
            target = self._file_target(file.name, "")
            found = self._library().item(SCRIPT, file.name, file.version)
            content = found.content or ""
            if (
                target is None
                or found.sha256 != file.sha256
                or not (found.binary or sha256_of(content) == file.sha256)
            ):
                raise ValidationError(
                    f"{file.name} arrived damaged (its hash doesn't match)"
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            if found.binary:
                self._write_blob(target, found)
            else:
                target.write_text(content, encoding="utf-8", newline="\n")

    def _write_blob(self, target: Path, item: LibraryItemDTO) -> None:
        """A file that is not text, written beside where it goes a chunk at a time, its
        hash checked, then moved into place."""
        import os
        import tempfile

        fd, tmp = tempfile.mkstemp(prefix=".install-", dir=target.parent)
        digest = hashlib.sha256()
        try:
            with os.fdopen(fd, "wb") as out:
                for chunk in self._library().open_blob(item.sha256):
                    digest.update(chunk)
                    out.write(chunk)
            if digest.hexdigest() != item.sha256:
                raise ValidationError(
                    f"{item.name} arrived damaged (its hash doesn't match)"
                )
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _write_workflow(self, name: str, content: str) -> None:
        """Installed anyway: written as published, though it doesn't check out
        against the steps here (the person said so)."""
        folder = self._config.civex_dir / "workflows"
        folder.mkdir(exist_ok=True)
        (folder / f"{name}.yaml").write_text(content, encoding="utf-8")

    def _plan(
        self,
        kind: str,
        name: str,
        version: int | None,
        replace: bool,
        force: bool,
    ) -> tuple[InstallPlan, dict[tuple[str, str], str]]:
        problem = name_problem(kind, name)
        if problem:
            raise ValidationError(problem)
        library = self._library()
        wanted = [library.item(kind, name, version)]
        plan = InstallPlan(steps=[])
        texts: dict[tuple[str, str], str] = {}
        for item in wanted:
            content = item.content or ""
            texts[(item.kind, item.name)] = content
            local = self._local_text(item.kind, item.name)
            had = local_version(item.history, local)
            here = here_status(item.version, item.history, local)
            plan.steps.append(InstallStep(item, self._target(item), here, had))
            # Never trust the text further than its name and hash.
            problem = name_problem(item.kind, item.name) or content_problem(
                item.kind, item.name, content
            )
            if problem is None and sha256_of(content) != item.sha256:
                problem = f"{item.filename} arrived damaged (its hash doesn't match)."
            if problem:
                plan.blocked.append(problem)
                continue
            if local is not None and had is None and not replace:
                plan.blocked.append(
                    f"{item.filename} has been changed here (it matches no version in "
                    "the library): replace it, or keep yours."
                )
            if here != SAME and had is not None and had > item.version:
                plan.warnings.append(
                    f"{item.filename} goes back from v{had} to v{item.version}."
                )
            if item.kind == WORKFLOW:
                # Runs find a workflow by its file's name or its `name:`.
                names = {item.name, name_in_text(content, item.name)}
                for path, wf in self._workflows.list_defs():
                    if path.stem != item.name and names & {path.stem, wf.name}:
                        plan.blocked.append(
                            f"Your workflow '{path.stem}' already has that name: "
                            "rename one of them first."
                        )
                for trigger in item.triggers:
                    plan.warnings.append(f"{item.name} runs by itself: {trigger}.")
                self._folder_files(item, replace, plan)
                plan.commands = commands_in_text(content)
                if plan.commands or plan.files:
                    plan.warnings.append(
                        f"{item.name} runs commands and files on this computer: install "
                        "it only if you trust whoever published them."
                    )
        return plan, texts

    def _target(self, item: LibraryItemDTO) -> str:
        return f"_civex/workflows/{item.filename}"

    def _local_text(self, kind: str, name: str) -> str | None:
        path: Path | None
        if kind == SCRIPT:
            base = self._config.civex_dir.resolve()
            path = (base / name).resolve()
            if name_problem(SCRIPT, name) or not path.is_relative_to(
                base / SCRIPT_FOLDER
            ):
                return None
        elif kind == WORKFLOW:
            path = self._workflows.find_path(name)
        if path is None or not path.is_file():
            return None
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        # Whether it is on is the person's here, not part of what was shared.
        return strip_enabled_text(text) if kind == WORKFLOW else text


def _file_sha(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


class _Own:
    """This project's own library (it is the authority): this computer
    publishes with no device's limits."""

    def __init__(self, svc: LibraryService) -> None:
        self._svc = svc

    def listing(self) -> list[LibraryItemDTO]:
        return self._svc.listing()

    def item(self, kind: str, name: str, version: int | None = None) -> LibraryItemDTO:
        return self._svc.item(kind, name, version)

    def publish(self, items: list[LibraryItemDTO]) -> PublishResult:
        return self._svc.accept(None, items)

    def put_blob(self, path: Path, sha256: str, size: int) -> None:
        """The bytes of a file that is not text, into this project's own store."""
        assert self._svc.files is not None
        self._svc.files.store_unless_stored(path)

    def open_blob(self, sha256: str) -> Any:
        assert self._svc.files is not None
        return self._svc.files.stream(sha256)

    def withdraw(self, kind: str, name: str, version: int | None, force: bool) -> None:
        self._svc.withdraw(None, kind, name, version, force)


class _Theirs:
    """The authority's library, over the sync connection. What the authority
    refuses comes back in its words, as the error this computer would raise
    for the same refusal; a server that can't be reached stays a `SyncError`."""

    def __init__(self, transport: SyncTransport) -> None:
        self._t = transport

    def _call(self, call, missing: str | None = None):
        try:
            return call()
        except FileNotFoundError:
            raise NotFoundError(missing or "Not in the library")
        except SyncError as e:
            if e.status == 403:
                raise NotAllowedError(str(e))
            if e.status == 404:
                raise ValidationError(
                    "The server has no library of shared workflows: update civex there"
                )
            if not e.retryable and e.status == 400:
                raise ValidationError(str(e))  # it refused what was sent
            raise

    def listing(self) -> list[LibraryItemDTO]:
        return [LibraryItemDTO.from_dict(d) for d in self._call(self._t.library)]

    def item(self, kind: str, name: str, version: int | None = None) -> LibraryItemDTO:
        which = f" version {version}" if version is not None else ""
        return LibraryItemDTO.from_dict(
            self._call(
                lambda: self._t.library_item(kind, name, version),
                f"The library has no {kind} called '{name}'{which}",
            )
        )

    def publish(self, items: list[LibraryItemDTO]) -> PublishResult:
        sent = self._call(lambda: self._t.publish([i.to_dict() for i in items]))
        return PublishResult.from_dict(sent)

    def put_blob(self, path: Path, sha256: str, size: int) -> None:
        """The bytes of a file that is not text to the authority, by hash (skipped
        when it has them), streamed from the file."""
        if sha256 not in self._call(lambda: self._t.missing_files([sha256])):
            return
        with path.open("rb") as source:
            self._call(lambda: self._t.upload_file(sha256, source, size))

    def open_blob(self, sha256: str) -> Any:
        return self._call(
            lambda: self._t.file_chunks(sha256),
            f"The library has no file {sha256[:12]}",
        )

    def withdraw(self, kind: str, name: str, version: int | None, force: bool) -> None:
        self._call(
            lambda: self._t.unpublish(kind, name, version, force),
            f"The library has no {kind} called '{name}'",
        )


__all__ = ["LibraryService", "parse_workflow"]
