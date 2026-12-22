from __future__ import annotations

from typing import Any


class CivexError(Exception):
    """Base for all domain errors — catch this to handle any civex failure.

    `kind`/`retryable` are what a job's error envelope carries, so a step that
    failed in-process and one that failed in a program produce the same shape.

    `retryable` means: could running this again, unchanged, plausibly
    succeed? It defaults to False, and stays False for anything that's a
    fact about the code or config rather than about the world — those fail
    identically forever, and retrying them is how you burn a queue.
    """

    kind = "civex_error"
    retryable = False


class ConfigError(CivexError):
    """Raised when no civex project can be found or config is invalid."""

    kind = "config_error"


class ConflictError(CivexError):
    """What was asked clashes with the state things are in now. Answered 409."""

    kind = "conflict"


class NotFoundError(CivexError):
    kind = "not_found"


class AlreadyExistsError(ConflictError):
    kind = "already_exists"


class ReleasePublishedError(ConflictError):
    """The release was published (or is yanked or withdrawn), so it is part of
    the record and can't be discarded; yank it. Answered 409."""

    kind = "release_published"


class ReleaseHeldBackError(ConflictError):
    """The release is held back (never published): it can be published or
    discarded, not withdrawn or yanked. Answered 409."""

    kind = "release_held_back"


class CodeReviewNeeded(ConflictError):
    """The release holds workflow code its maker has not yet looked at and
    confirmed (`ReleaseService.confirm_code`): it can't be published or
    deposited until then. Answered 409."""

    kind = "code_review_needed"


class FeatureUnavailableError(CivexError):
    """The server this request reached doesn't offer the feature the route is
    part of (`domain.features`). Answered 501, never a 404: the route exists,
    this host doesn't do it."""

    def __init__(self, feature: str) -> None:
        from civex.domain.features import unavailable_message

        self.feature = feature
        super().__init__(unavailable_message(feature))


class ValidationError(CivexError):
    kind = "validation_error"


class NotAllowedError(CivexError):
    """Whoever asked may not do this (a device publishing to a library it
    hasn't been allowed to). The API answers 403."""

    kind = "not_allowed"


class FieldValueError(ValidationError):
    """A value its field doesn't allow. `path` names the field as a history
    entry does (`data.<field id>`), so whoever shows the refusal can show the
    field itself, to be fixed, rather than only a sentence about it."""

    def __init__(self, message: str, path: str) -> None:
        super().__init__(message)
        self.path = path


class RuleBroken(ValidationError):
    """A value that breaks a rule its field was given (a minimum, a list of
    choices, a length, a date's range or precision), as opposed to one that is
    not a value of that kind at all. Both refuse a person's own write; a record
    that arrives by sync with such a value is taken in and flagged instead."""


class StaleVersionError(ConflictError):
    """What was being saved is based on a version that is no longer the newest:
    someone saved in between. Answered 409; reload and save again."""

    kind = "stale_version"


class ConflictMovedError(ConflictError):
    """The value being put back has changed since the conflict was recorded, so
    what a person was shown is no longer what is there. `current` is what is
    there now: show it and ask again."""

    kind = "conflict_moved"

    def __init__(self, message: str, current: Any = None) -> None:
        super().__init__(message)
        self.current = current


class DuplicateRecordError(ValidationError):
    """A write would give two records the same values for a schema's unique
    key. A ValidationError, so every caller that skips or reports a bad row
    already handles it. `existing_id`/`existing_name` name the record that
    already holds the values and `fields` the key's field names."""

    kind = "duplicate_record"

    def __init__(
        self,
        message: str,
        existing_id: str | None = None,
        fields: list[str] | None = None,
        existing_name: str | None = None,
    ) -> None:
        super().__init__(message)
        self.existing_id = existing_id
        self.existing_name = existing_name
        self.fields = fields or []


class WorkflowValidationError(ValidationError):
    """A workflow's steps violate their steps' declared contracts.

    Carries `errors` -- a list of `{"step": str | None, "message": str}` --
    alongside the flattened message every `ValidationError` has, so a caller
    that wants to point a user at the specific offending step (e.g. the
    workflows API, CIVEX-109) doesn't have to parse one back out of a
    newline-joined string.
    """

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        self.errors = errors
        super().__init__("\n".join(e["message"] for e in errors))


class VolumeUnavailableError(CivexError):
    # A volume that's offline now may well be back on the next attempt.
    kind = "volume_unavailable"
    retryable = True


class TrackedReadOnlyError(ValidationError):
    """Something tried to write, move or remove a file on a tracked drive,
    whose files Civex only ever reads (`VolumeAwareFileObjectStore._mutable`).
    Never retryable: the drive stays read-only."""

    kind = "tracked_read_only"


class BucketBusyError(VolumeUnavailableError):
    """A bucket that answered "slow down" or a 5xx, or did not answer in time,
    after civex asked again: it is there, and busy. Not a full or missing
    volume: the caller waits `retry_after` seconds and asks again (503 with
    `Retry-After`, not 507)."""

    kind = "bucket_busy"

    def __init__(self, message: str, retry_after: int = 5) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class UploadBusyError(CivexError):
    """Another request is working on the same file (a part upload being begun
    or finished): nothing was done, ask again."""

    kind = "upload_busy"
    retryable = True


class TransferHoldsBusyError(CivexError):
    """The list of cancelled transfers was being changed elsewhere (another
    window, the command line) for longer than a change waits: nothing was
    changed, ask again."""

    kind = "transfer_holds_busy"
    retryable = True


class DatabaseUnavailableError(CivexError):
    """Raised when a docker-managed project's database can't be reached/recovered."""

    kind = "database_unavailable"
    retryable = True


class DatabaseTooNewError(CivexError):
    """The project's database was migrated by a newer civex than this one, so
    it holds a schema revision this civex has never heard of.

    Carries the facts a person needs (which database, which revisions, which
    civex) as fields, so the CLI can lay them out and the API can return them
    without either parsing the message. `str(error)` is the one-paragraph
    summary for logs and plain output."""

    kind = "database_too_new"

    def __init__(
        self,
        message: str,
        *,
        database: str = "",
        revisions: list[str] | None = None,
        civex_version: str = "",
        known_head: str | None = None,
    ) -> None:
        super().__init__(message)
        self.database = database
        self.revisions = revisions or []
        self.civex_version = civex_version
        self.known_head = known_head


class CopyStopped(CivexError):
    """Copying a file into the store was stopped before it finished (the
    caller's `stop` said so); nothing of it was kept."""


class JobCancelled(CivexError):
    """A workflow run was stopped by a person (or by Stop automation) while it
    was running. Raised between steps; the steps that already ran are attached
    as `.step_executions`, as for a failure."""


class GCAlreadyRunningError(ConflictError):
    """Raised when a garbage-collection pass is requested while another is
    already in progress. Two concurrent sweeps over the same object store
    would race on delete()'s exists-then-unlink check and could disagree
    about what's collectible if a reference is written mid-sweep; safe to
    just retry once the other run finishes."""

    kind = "gc_already_running"
    retryable = True


class VolumeFullError(CivexError):
    kind = "volume_full"


class AllVolumesFull(CivexError):
    kind = "all_volumes_full"


class StepExecutionError(CivexError):
    """Raised when a step fails to run: a `run:` command exiting non-zero, a
    built-in raising, a step running out of time or going past its limits.

    `kind` and `retryable` are what the failure declared, passed straight
    through rather than re-classified."""

    kind = "step_error"

    def __init__(
        self,
        message: str,
        kind: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        if kind is not None:
            self.kind = kind
        if retryable is not None:
            self.retryable = retryable


class StepTimeoutError(StepExecutionError):
    """Raised when a step run exceeds its wall-clock timeout and the host
    had to kill its process group."""

    # The one step failure that is genuinely about the world rather than
    # the code: a run that blew its budget on a slow filesystem or a
    # contended machine can succeed on the next attempt.
    kind = "timeout"
    retryable = True


class CapabilityDeniedError(StepExecutionError):
    """Raised when a step asks for something its `needs.capabilities` does not
    list."""

    kind = "capability_denied"

    def __init__(self, method: str, action: str | None = None) -> None:
        self.method = method
        self.action = action
        fix = (
            f": add '{action}' (or '{method}') to needs.capabilities" if action else ""
        )
        super().__init__(f"step is not declared to use capability '{method}'{fix}")


class StepContractError(CivexError):
    """Raised when a step's answer or outputs break the step contract: a `run:`
    step's answer is not what `parse_response` accepts, or a step's outputs are
    not JSON-serializable (caught at the step that produced them, not later and
    further away when the job record is written)."""

    kind = "step_contract_error"


class CoercionError(ValidationError):
    def __init__(
        self, field_name: str, dtype: str, raw: str, extra: str | None = None
    ) -> None:
        self.field_name = field_name
        self.dtype = dtype
        self.raw = raw
        msg = f"Cannot coerce '{raw}' to {dtype} for field '{field_name}'"
        if extra:
            msg += f": {extra}"
        super().__init__(msg)
