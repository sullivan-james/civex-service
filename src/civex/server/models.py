"""
Pydantic models for the HTTP boundary only.
DTOs (domain/dtos.py) stay as plain dataclasses throughout the service layer.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from civex.domain.audit_diff import THINNED, entry_snapshots
from civex.domain.query import RecordQuery
from civex.domain.naming import MAX_DESCRIPTION_LENGTH
from civex.domain.release import ReleaseScope
from civex.domain.release_rules import ReleaseRules
from civex.workflows import not_saved, step_counts
from civex.workflows.failure_place import failed_at
from civex.workflows.trial import clip_value
from civex.workflows.logs import collapse, in_step_order
from civex.workflows.step_environment import bounded as bounded_environment
from civex.workflows.hosted_runs import (
    SavingProgress,
    STAGES,
    MAX_SETUP_LOG_LINES,
    MAX_STEP_LOG_LINES,
    MAX_WARNINGS,
    MAX_FACT_CHARS,
    MAX_PACKAGES,
    MAX_SETUP_COMMANDS,
    HostArtifact,
    HostChainLink,
    HostEnvironment,
    HostRun,
    HostRunDetail,
)
from civex.domain.table_import import ColumnChoice, ImportSpec
from civex.domain.dtos import (
    POINTS_DEFAULT_LIMIT,
    RecordPoints,
    ExportDefinitionDTO,
    AuditBatchDTO,
    AuditEventDTO,
    AuditLogDTO,
    DatasetDTO,
    FieldDTO,
    NameIssue,
    RecordDTO,
    RecordBulkEditPlanDTO,
    RecordBulkEditResultDTO,
    RecordMovePlanDTO,
    ReferrerGroupDTO,
    RestoreAllPlanDTO,
    RestoreAllResultDTO,
    RestorePlanDTO,
    RetentionReportDTO,
    RevertPlanDTO,
    SchemaDeleteImpactDTO,
    SchemaDTO,
    ViewDTO,
    WorkflowJobDTO,
)
from civex.services.ai_usage_service import TokenUsageBucket
from civex.services.analytics_service import (
    AuditEventPoint,
    DurationDistribution,
    JobStatusPoint,
    StepFailurePoint,
    RecordCount,
    RecordGrowthPoint,
    TriggerBreakdownPoint,
)


# --- Schemas ---


class FieldResponse(BaseModel):
    id: str
    name: str
    label: str | None = Field(
        default=None,
        description=(
            "Human-facing display name. Null means none was set — render "
            "the name title-cased instead."
        ),
    )
    description: str | None = Field(
        default=None, description="What the field holds, in free text."
    )
    term: str | None = Field(
        default=None,
        description=(
            "The concept it stands for in a shared vocabulary, as an absolute "
            "IRI. Null: none given."
        ),
    )
    type: str
    required: bool
    restrictions: dict[str, Any] = {}
    default: Any | None = None

    @classmethod
    def from_dto(cls, dto: FieldDTO) -> FieldResponse:
        return cls(
            id=str(dto.id),
            name=dto.name,
            label=dto.label,
            description=dto.description,
            term=dto.term,
            type=dto.dtype,
            required=dto.required,
            restrictions=dto.restrictions,
            default=dto.default_value,
        )


class ChartModel(BaseModel):
    """A chart: bars (what the records are grouped by and what each bar
    shows) or a map of a location field. The same shape for a kind's charts,
    the explorer and the Analytics page's cards."""

    id: str = Field(description="The chart's id, unique in its list.")
    title: str | None = Field(
        default=None, description="Its title; None names it for what it shows."
    )
    size: Literal["small", "large"] = Field(
        default="small",
        description="How big its card is: the usual size, or large (the full "
        "width of where it is shown, and taller).",
    )
    map: str | None = Field(
        default=None,
        description="A map: the location field ('field', or 'kind.field' for "
        "a kind above). A map has no groupings or measures.",
    )
    group_by: list[str] = Field(
        default_factory=list,
        description="Up to 3 groupings, as POST /records/summary takes them "
        "('field', 'kind.field', with ':month' or ':5' and the like).",
    )
    measures: list[str] = Field(
        default_factory=lambda: ["count"],
        description="What each bar shows, as POST /records/summary takes them "
        "('count', 'mean:depth', 'inside:recording').",
    )
    sort: dict[str, str] | None = Field(
        default=None,
        description="{column, direction}: its table sorted by one of its "
        "groupings' or measures' keys, 'asc' or 'desc'. None: the groups' order.",
    )
    show: Literal["chart", "bars", "line", "pie", "table"] = Field(
        default="chart",
        description="How it is drawn: 'chart' picks from what it groups by (a "
        "line over time for dates, bars otherwise), or bars, a line, a pie or "
        "its table of numbers.",
    )
    chart_measure: str | None = Field(
        default=None,
        description="The measure the chart draws (one of `measures`); None: "
        "the first that is a number.",
    )

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ChartModel:
        return cls(**d)

    def to_dict(self) -> dict[str, Any]:
        """As the service takes it: a map carries only its field."""
        if self.map is not None:
            out: dict[str, Any] = {"id": self.id, "map": self.map}
            if self.title:
                out["title"] = self.title
            if self.size != "small":
                out["size"] = self.size
            return out
        return self.model_dump(exclude_none=True, exclude={"map"})


class SetChartsRequest(BaseModel):
    charts: list[ChartModel] = Field(
        description="Every chart a list of this kind opens with, in order "
        "(this replaces the list; an empty list leaves it with none)."
    )


class SchemaResponse(BaseModel):
    id: str
    name: str
    label: str | None = Field(
        default=None,
        description=(
            "Human-facing display name. Null means none was set — render "
            "the name title-cased instead."
        ),
    )
    description: str | None
    term: str | None = Field(
        default=None,
        description=(
            "The concept it stands for in a shared vocabulary, as an absolute "
            "IRI. Null: none given."
        ),
    )
    parent_id: str | None
    display_template: str | None = Field(
        default=None,
        description=(
            "Template that names this schema's records; fields in braces, "
            "formats after a colon. Null means the first plain value is used."
        ),
    )
    fields: list[FieldResponse]
    unique_keys: list[list[str]] = Field(
        default_factory=list,
        description=(
            "Uniqueness policies: each a list of this schema's own field names "
            "whose values no two records may share, within the same parent "
            "record (or the same collection, for a top-level record)."
        ),
    )
    charts: list[ChartModel] = Field(
        default_factory=list,
        description="The charts a list of this kind opens with, in order. "
        "Empty: it has none.",
    )
    deleted_at: datetime | None = Field(
        default=None,
        description="When this schema was soft-deleted. Null means live.",
    )

    @classmethod
    def from_dto(cls, dto: SchemaDTO) -> SchemaResponse:
        return cls(
            id=str(dto.id),
            name=dto.name,
            label=dto.label,
            description=dto.description,
            term=dto.term,
            parent_id=str(dto.parent_id) if dto.parent_id else None,
            display_template=dto.display_template,
            fields=[FieldResponse.from_dto(f) for f in dto.fields],
            unique_keys=dto.unique_key_names,
            charts=[ChartModel.from_dict(c) for c in dto.charts],
            deleted_at=dto.deleted_at,
        )


class SetUniqueKeysRequest(BaseModel):
    keys: list[list[str]] = Field(
        description=(
            "The schema's complete list of uniqueness keys, replacing the "
            "current one; each key is a list of the schema's own field names. "
            "An empty list removes every policy."
        ),
    )


class FromFilenamePreviewRequest(BaseModel):
    filename: str = Field(
        default="",
        description="A file name to try the patterns on; blank only checks them.",
    )
    patterns: list[str] = Field(
        description="The rule's patterns, tried in order (the `from_filename` rule's `pattern`)."
    )
    kind: str = Field(
        description="The field type the value is read as, e.g. 'datetime'."
    )
    filenames: list[str] = Field(
        default_factory=list,
        max_length=500,
        description="More file names to try the patterns on, each answered in "
        "`results`: what a pattern built from an example makes of every name.",
    )


class FromFilenameResult(BaseModel):
    filename: str
    value: Any = Field(
        default=None, description="What the name gives; null when no pattern matches."
    )
    error: str | None = Field(
        default=None,
        description="A pattern matched but what it captured isn't a value of the kind.",
    )


class FromFilenamePreviewResponse(BaseModel):
    problems: list[str | None] = Field(
        description="Per pattern: why it can't be used, or null when it can."
    )
    value: Any = Field(
        default=None,
        description="What the file name gives; null when no pattern matches or one has a problem.",
    )
    error: str | None = Field(
        default=None,
        description="A pattern matched but what it captured isn't a value of the kind.",
    )
    results: list[FromFilenameResult] = Field(
        default_factory=list,
        description="For each of `filenames`, in order: what it gives.",
    )


class PreviewNameRequest(BaseModel):
    template: str = Field(
        description="The template to try, e.g. '{site}-{taken_on:YYYY-MM}'."
    )
    values: dict[str, Any] = Field(
        default_factory=dict,
        description="Field values (keyed by field name) of the sample record to render against.",
    )
    kind: Literal["record", "file"] = Field(
        default="record",
        description=(
            "'record' renders a record's name; 'file' renders a download name: "
            "the stem, with an example extension added (the file always keeps "
            "its own), so `{ext}` can't be used."
        ),
    )


class PreviewNameResponse(BaseModel):
    name: str | None = Field(
        description="The rendered text, or null when the template renders to nothing."
    )
    error: str | None = Field(
        default=None, description="Why the template is not valid, if it is not."
    )


class PreviewFormulaRequest(BaseModel):
    expression: str = Field(
        description="The formula to try, e.g. 'mass / height ** 2' or "
        "'days_between(start, end)'."
    )
    result: (
        Literal["float", "integer", "string", "boolean", "date", "datetime"] | None
    ) = Field(
        default=None,
        description="What it gives; null works it out from the formula.",
    )
    decimals: int | None = Field(
        default=None, description="Decimal places for a decimal result."
    )
    field: str | None = Field(
        default=None,
        description="The formula field being edited, if it exists already (a "
        "formula can't read itself).",
    )
    record_id: str | None = Field(
        default=None,
        description="Work it out for this record (of the schema). With neither "
        "this nor 'values', the schema's most recently changed record.",
    )
    values: dict[str, Any] | None = Field(
        default=None,
        description="Or work it out over these values (by field name, as stored).",
    )


class PreviewFormulaResponse(BaseModel):
    value: Any = Field(
        default=None,
        description="What the formula gives, as a field of its result type holds "
        "it; null when blank or when it can't be worked out.",
    )
    error: str | None = Field(
        default=None,
        description="Why it can't be worked out for that record (divided by "
        "zero, a value of the wrong kind), if so.",
    )
    problem: str | None = Field(
        default=None,
        description="Why the formula can't be saved (an unknown field, kinds "
        "that don't fit, a circle of formulas), if so.",
    )
    result: str | None = Field(default=None, description="The result type it gives.")
    record_id: str | None = Field(
        default=None, description="The record it was worked out for, if any."
    )
    record_name: str | None = Field(default=None, description="That record's name.")


class SchemaDeleteImpactResponse(BaseModel):
    child_schema_count: int = Field(
        description="Schemas that inherit from this one, directly or transitively — informational only, they are not deleted along with it, but their presence blocks a later purge."
    )
    record_count: int = Field(
        description="Records typed by this schema itself, across every collection — deleted along with it."
    )

    @classmethod
    def from_dto(cls, dto: SchemaDeleteImpactDTO) -> SchemaDeleteImpactResponse:
        return cls(
            child_schema_count=dto.child_schema_count, record_count=dto.record_count
        )


class NameIssueResponse(BaseModel):
    kind: str = Field(description="'schema' or 'field'.")
    schema_name: str
    name: str
    suggestion: str | None = Field(
        default=None, description="Slugified alternative; null if undecidable."
    )

    @classmethod
    def from_dto(cls, dto: NameIssue) -> NameIssueResponse:
        return cls(
            kind=dto.kind,
            schema_name=dto.schema_name,
            name=dto.name,
            suggestion=dto.suggestion,
        )


class AddFieldRequest(BaseModel):
    name: str = Field(
        description=(
            "Machine key: lowercase letters, digits and underscores, not "
            "starting with a digit. This is what workflows and CSV headers "
            "reference."
        )
    )
    label: str | None = Field(
        default=None,
        description="Optional human-facing display name; free text.",
    )
    description: str | None = Field(
        default=None,
        max_length=MAX_DESCRIPTION_LENGTH,
        description="Optional: what the field holds, in free text.",
    )
    term: str | None = Field(
        default=None,
        description=(
            "Optional: the concept it stands for in a shared vocabulary, as an "
            "absolute IRI (https://…, urn:…)."
        ),
    )
    type: str
    required: bool = False
    restrictions: dict[str, Any] | None = None
    default: Any | None = None


class CreateSchemaRequest(BaseModel):
    name: str = Field(
        description=(
            "Machine key: lowercase letters, digits and underscores, not "
            "starting with a digit."
        )
    )
    label: str | None = Field(
        default=None,
        description="Optional human-facing display name; free text.",
    )
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION_LENGTH)
    term: str | None = Field(
        default=None,
        description=(
            "Optional: the concept it stands for in a shared vocabulary, as an "
            "absolute IRI (https://…, urn:…)."
        ),
    )
    parent: str | None = None
    fields: list[AddFieldRequest] | None = None


class UpdateSchemaRequest(BaseModel):
    rename: str | None = None
    label: str | None = Field(
        default=None,
        description=(
            "New display name. Send an empty string to clear it and fall "
            "back to the derived label; omit the key to leave it unchanged."
        ),
    )
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION_LENGTH)
    term: str | None = Field(
        default=None,
        description=(
            "The concept it stands for in a shared vocabulary, as an absolute "
            "IRI. Send an empty string to clear it; omit the key to leave it "
            "unchanged."
        ),
    )
    display_template: str | None = Field(
        default=None,
        description=(
            "Template that names the schema's records. Send an empty string "
            "to clear it; omit the key to leave it unchanged."
        ),
    )


class UpdateFieldRequest(BaseModel):
    rename: str | None = None
    label: str | None = Field(
        default=None,
        description=(
            "New display name. Send an empty string to clear it and fall "
            "back to the derived label; omit the key to leave it unchanged."
        ),
    )
    description: str | None = Field(
        default=None,
        max_length=MAX_DESCRIPTION_LENGTH,
        description=(
            "What the field holds, in free text. Send an empty string to clear "
            "it; omit the key to leave it unchanged."
        ),
    )
    term: str | None = Field(
        default=None,
        description=(
            "The concept it stands for in a shared vocabulary, as an absolute "
            "IRI. Send an empty string to clear it; omit the key to leave it "
            "unchanged."
        ),
    )
    required: bool | None = None
    restrictions: dict[str, Any] | None = None
    default: Any | None = None


class ReorderFieldsRequest(BaseModel):
    order: list[str]  # list of field UUIDs as strings


# --- Views ---


class ViewResponse(BaseModel):
    id: str
    schema_id: str
    schema_name: str
    name: str
    columns: list[str] = Field(
        description="Base schema field names to show, in order (own or "
        "inherited). May also include single-hop reference-field joins as "
        "'ref_field.target_field' (e.g. 'customer.email')."
    )
    filter_tree: dict[str, Any] | None = Field(
        default=None,
        description="AND/OR filter tree, same shape as the records 'filter' "
        "query parameter (conditions may name an ancestor or descendant "
        "schema).",
    )
    sort: list[dict[str, Any]] = Field(
        description="Ordered list of {field, direction} entries; direction "
        "is 'asc' or 'desc'."
    )
    files_layout: Literal["tree", "grouped", "flat"] = Field(
        default="tree",
        description="How the view's files are arranged when exported as a "
        "folder or zip: 'tree' puts each file in a folder per record above it "
        "(Encounter/Recording/Selection/...), 'grouped' keeps the folders above "
        "the records that hold the files but gathers those records' files into "
        "one folder named for their kind (Encounter/Recording/Selections/...), "
        "'flat' puts every file in one folder.",
    )

    @classmethod
    def from_dto(cls, dto: ViewDTO) -> ViewResponse:
        return cls(
            id=str(dto.id),
            schema_id=str(dto.schema_id),
            schema_name=dto.schema_name,
            name=dto.name,
            columns=dto.columns,
            filter_tree=dto.filter_tree,
            sort=dto.sort,
            files_layout=dto.files_layout,  # type: ignore[arg-type]
        )


class CreateViewRequest(BaseModel):
    name: str = Field(
        description=(
            "What the view is called, in your own words -- spaces, capitals "
            "and punctuation are fine. Only '/', '\\' and control "
            "characters are refused. Unique per schema."
        )
    )
    columns: list[str] | None = Field(
        default=None,
        description="Base schema field names to show, in order. May also "
        "include single-hop reference-field joins as 'ref_field.target_field'.",
    )
    filter_tree: dict[str, Any] | None = Field(
        default=None,
        description="AND/OR filter tree, same shape as the records 'filter' "
        "query parameter (conditions may name an ancestor or descendant "
        "schema).",
    )
    sort: list[dict[str, Any]] | None = Field(
        default=None,
        description="Ordered list of {field, direction} entries; direction "
        "is 'asc' or 'desc'.",
    )
    files_layout: Literal["tree", "grouped", "flat"] = Field(
        default="tree",
        description="How the view's files are arranged when exported: 'tree' "
        "(a folder per record above each file) or 'flat' (all in one folder).",
    )


class UpdateViewRequest(BaseModel):
    rename: str | None = Field(
        default=None, description="New name; same rules as when creating."
    )
    columns: list[str] | None = Field(
        default=None,
        description="Replace the column list; omit the key to leave it unchanged.",
    )
    filter_tree: dict[str, Any] | None = Field(
        default=None,
        description="Replace the filter tree; send null to clear it, omit "
        "the key to leave it unchanged.",
    )
    sort: list[dict[str, Any]] | None = Field(
        default=None,
        description="Replace the sort order; omit the key to leave it unchanged.",
    )
    files_layout: Literal["tree", "grouped", "flat"] | None = Field(
        default=None,
        description="Change how the view's files are arranged when exported; "
        "omit the key to leave it unchanged.",
    )


class PreviewViewRequest(BaseModel):
    columns: list[str] | None = Field(
        default=None,
        description="Same shape as a view's 'columns' -- base schema field "
        "names and/or single-hop reference-field joins. Validated the same "
        "way, but not persisted.",
    )
    filter_tree: dict[str, Any] | None = Field(
        default=None,
        description="Same shape as a view's 'filter_tree'.",
    )
    sort: list[dict[str, Any]] | None = Field(
        default=None,
        description="Same shape as a view's 'sort': the schema's own or an "
        "inherited field, each ascending or descending.",
    )
    limit: int = Field(default=50, le=1000, ge=1)
    offset: int = Field(default=0, ge=0)


class PreviewViewResponse(BaseModel):
    rows: list[dict[str, Any]] = Field(
        description="One dict per matching record, keyed by column (joined "
        "columns use the 'ref_field.target_field' key)."
    )
    total: int = Field(
        description="Total matching records regardless of 'limit'/'offset'."
    )


# --- Datasets ---


class DatasetResponse(BaseModel):
    id: str
    name: str
    description: str | None
    record_count: int
    deleted_at: datetime | None = Field(
        default=None,
        description="When this collection was soft-deleted. Null means live.",
    )
    timezone: str | None = Field(
        default=None,
        description=(
            "IANA timezone (e.g. 'America/Chicago') that datetime values in "
            "this collection are read and shown in. Null means unset: "
            "offset-less input is read as UTC and the UI uses the viewer's "
            "own zone. A datetime field's own `timezone` restriction "
            "overrides this."
        ),
    )
    scope: str = Field(
        default="local",
        description=(
            "Who may reference this collection's records: 'local' (only "
            "records in this collection) or 'global' (records in any "
            "collection)."
        ),
    )

    @classmethod
    def from_dto(cls, dto: DatasetDTO) -> DatasetResponse:
        return cls(
            id=str(dto.id),
            name=dto.name,
            description=dto.description,
            record_count=dto.record_count,
            deleted_at=dto.deleted_at,
            timezone=dto.timezone,
            scope=dto.scope,
        )


class CreateDatasetRequest(BaseModel):
    name: str
    description: str | None = None
    timezone: str | None = Field(
        default=None,
        description="IANA timezone for datetime values in this collection. Omit or null to leave unset.",
    )
    scope: str = Field(
        default="local",
        description="'local' (default) or 'global' -- see the collection's `scope`.",
    )


class UpdateDatasetRequest(BaseModel):
    rename: str | None = None
    description: str | None = None
    timezone: str | None = Field(
        default=None,
        description=(
            "IANA timezone for datetime values in this collection. Omit or "
            "null to leave unchanged; an empty string clears it back to unset."
        ),
    )
    scope: str | None = Field(
        default=None,
        description=(
            "'local' or 'global'. Omit or null to leave unchanged. A global "
            "collection that other collections reference can't become local."
        ),
    )


# Collection aliases (user-facing rename of Dataset → Collection)
CollectionResponse = DatasetResponse
CreateCollectionRequest = CreateDatasetRequest
UpdateCollectionRequest = UpdateDatasetRequest


# --- Records ---


class RecordRef(BaseModel):
    id: str
    schema_name: str
    natural_name: str | None


class OrphanResponse(BaseModel):
    record: RecordRef
    collection: str | None = Field(description="The collection it is in.")
    above: list[RecordRef] = Field(
        description="The deleted records directly above it, topmost first."
    )


class OrphansResponse(BaseModel):
    total: int = Field(description="How many live records sit under a deleted one.")
    items: list[OrphanResponse] = Field(description="Up to `limit` of them.")


class RestoreSelectedRequest(BaseModel):
    ids: list[str] = Field(
        max_length=5000, description="The deleted records to restore."
    )
    with_parents: bool = Field(
        default=True,
        description="Also restore the deleted records above a chosen one, each "
        "by itself. Without it, a record under a deleted record is left.",
    )


class RestoreSelectedResponse(BaseModel):
    restored: int = Field(description="Chosen records that came back.")
    came_back: int = Field(
        description="Records live again in all, counting the parents brought back."
    )
    left: int = Field(description="Chosen records still deleted, and why not.")
    stopped: bool = Field(
        default=False,
        description="Stopped by the person (`X-Civex-Progress` cancel) before "
        "it was done: what came back stays.",
    )
    problem: str | None = Field(
        default=None,
        description="Why it stopped when a later chunk could not go ahead.",
    )


class RecordQueryRequest(BaseModel):
    """Every record a query (`collection`, `schema_name`, `within`, `filter`,
    `where`, `search`) lists: the same selectors as listing records."""

    collection: str | None = Field(
        default=None, description="With a query: the collection the records are in."
    )
    schema_name: str | None = Field(
        default=None, description="With a query: only records of this schema."
    )
    within: str | None = Field(
        default=None,
        description="With a query: only records of 'schema_name' beneath this record.",
    )
    filter: dict[str, Any] | None = Field(
        default=None, description="A filter tree, as for listing records."
    )
    where: list[str] = Field(default_factory=list, description="'field=value' terms.")
    search: str | None = Field(
        default=None, description="Text to look for in the records' values."
    )
    search_fields: list[str] | None = Field(
        default=None,
        description="Look for 'search' only in these fields of 'schema_name'.",
    )
    created_after: datetime | None = Field(
        default=None,
        description="Only records added at or after this instant (ISO 8601; no "
        "offset means UTC).",
    )
    created_before: datetime | None = Field(
        default=None,
        description="Only records added before this instant (ISO 8601; no "
        "offset means UTC).",
    )

    def to_query(self) -> RecordQuery:
        return RecordQuery(
            collection=self.collection,
            schema=self.schema_name,
            within=self.within,
            filter_tree=self.filter,
            where=self.where,
            search=self.search,
            search_fields=self.search_fields,
            created_after=self.created_after,
            created_before=self.created_before,
        )


class RecordSelectionRequest(RecordQueryRequest):
    """Which records: either exactly `ids`, or every record the query
    (`collection`, `schema_name`, `within`, `filter`, `where`, `search`)
    lists: the same selectors as listing records, so "all N matching" is
    exactly what a list with those filters shows."""

    ids: list[str] | None = Field(
        default=None,
        description="Exactly these records (ids or prefixes). The query fields "
        "are then ignored.",
    )


class NoteResponse(BaseModel):
    """A note left on a record, or a reply in a note's thread."""

    id: str
    record_id: str = Field(description="The record the note is on.")
    thread_id: str | None = Field(
        default=None,
        description="For a reply, the note that starts its thread; null for a "
        "note that starts one.",
    )
    body: str = Field(description="The note's text (plain).")
    author: str | None = Field(default=None, description="Who wrote it.")
    created_at: datetime
    edited_at: datetime | None = Field(
        default=None, description="When its words were last changed, if ever."
    )
    resolved_at: datetime | None = Field(
        default=None, description="When it was marked resolved; null while open."
    )
    resolved_by: str | None = Field(
        default=None,
        description="Who resolved it. A thread is resolved as a whole, on the "
        "note that starts it.",
    )
    deleted_at: datetime | None = Field(
        default=None, description="When it was deleted; null while it is there."
    )
    replies: list[NoteResponse] = Field(
        default_factory=list,
        description="A thread's replies, oldest first (listed on the note that "
        "starts it, when a record's notes are listed; empty otherwise).",
    )

    @classmethod
    def from_dto(cls, dto: Any) -> NoteResponse:
        return cls(
            id=str(dto.id),
            record_id=str(dto.record_id),
            thread_id=str(dto.thread_id) if dto.thread_id else None,
            body=dto.body,
            author=dto.author,
            created_at=dto.created_at,
            edited_at=dto.edited_at,
            resolved_at=dto.resolved_at,
            resolved_by=dto.resolved_by,
            deleted_at=dto.deleted_at,
            replies=[cls.from_dto(r) for r in getattr(dto, "replies", [])],
        )


class NoteRequest(BaseModel):
    """A note's text."""

    body: str = Field(description="Plain text, at most 4000 characters.")


class NoteResolveRequest(BaseModel):
    """Resolve a note's thread, or open it again."""

    resolved: bool = Field(
        default=True, description="True to mark it resolved, false to reopen it."
    )


class OpenNotesResponse(BaseModel):
    """Threads not yet resolved among the records a query lists."""

    notes: int = Field(description="Open threads (a note and its replies count once).")
    records: int = Field(description="Records with at least one open thread.")


class RecordSummaryRequest(RecordQueryRequest):
    """Summarise the records a query lists: group them by field values and
    work out measures over each group. `schema_name` is required (the kind
    summarised); `collection` may be left out for every collection."""

    group_by: list[str] = Field(
        default_factory=list,
        description="Up to 3 groupings, each 'field' or 'schema.field' (a field "
        "of a kind above), then optionally ':year', ':month', ':week' or ':day' "
        "for a date, or ':<width>' for a number in ranges that wide (e.g. "
        "'depth:5'). A list field (tags, links) groups by each item.",
    )
    measures: list[str] = Field(
        default_factory=lambda: ["count"],
        description="What to work out: 'count' (records), or 'measure:field' "
        "with measure one of filled, distinct, min, max, mean, sum (which a "
        "field allows is its type's 'measures' in GET /schemas/field-types).",
    )
    limit: int = Field(
        default=1000,
        description="The most groups returned; past it the answer is 'truncated'.",
    )


class QualityRecordsRequest(RecordQueryRequest):
    """The records a query lists that have one issue, a page at a time."""

    issue: str = Field(
        description="The kind of issue: breaks_rule, blank, duplicate_key, "
        "broken_reference or missing_file."
    )
    field: str | None = Field(
        default=None,
        description="Only this field's issue (a uniqueness key is named by its "
        "fields, comma-separated). Omitted, any field.",
    )
    kind: str | None = Field(
        default=None,
        description="Only records of this kind (when the query lists several).",
    )
    limit: int = Field(default=50, ge=1, le=1000, description="The most records.")
    offset: int = Field(default=0, ge=0, description="How many to skip.")


class QualityExampleResponse(BaseModel):
    record_id: str = Field(description="The record.")
    record_name: str | None = Field(description="Its name, as lists show it.")
    message: str = Field(description="What is wrong with it, in plain words.")


class QualityIssueResponse(BaseModel):
    issue: str = Field(description="The kind of issue (see 'issues').")
    field: str = Field(
        description="The field's name, or a uniqueness key's fields comma-separated."
    )
    field_label: str = Field(description="The field (or key) as a person reads it.")
    count: int = Field(description="How many times it was found (exact).")
    examples: list[QualityExampleResponse] = Field(
        description="A few of the records (at most 5)."
    )
    filter: dict[str, Any] | None = Field(
        description="A filter tree listing exactly these records, when one can "
        "say it (an empty field); else list them with /records/quality/records."
    )


class QualityBlanksResponse(BaseModel):
    field: str = Field(description="The field's name.")
    field_label: str = Field(description="The field as a person reads it.")
    required: bool = Field(description="Whether the field is marked required.")
    blank: int = Field(description="How many records leave it empty.")
    filter: dict[str, Any] | None = Field(
        description="A filter tree listing those records, when one can say it."
    )


class QualityKindResponse(BaseModel):
    schema_name: str = Field(description="The kind of record.")
    schema_label: str = Field(description="The kind as a person reads it.")
    records: int = Field(description="How many of the records checked are this kind.")
    records_with_issues: int = Field(description="How many of them have any issue.")
    issues: list[QualityIssueResponse] = Field(
        description="One line per issue and field, issues in a fixed order."
    )
    blanks: list[QualityBlanksResponse] = Field(
        description="Every own field of the kind and how many leave it empty "
        "(an issue only where the field is required)."
    )


class QualityIssueKindResponse(BaseModel):
    name: str = Field(description="The issue's name.")
    label: str = Field(description="A few words, as a heading.")
    description: str = Field(description="What it means, in one sentence.")


class QualityReportResponse(BaseModel):
    records: int = Field(description="How many records were checked.")
    records_with_issues: int = Field(description="How many have any issue.")
    kinds: list[QualityKindResponse] = Field(description="Per kind of record.")
    issues: list[QualityIssueKindResponse] = Field(
        description="Every kind of issue a check looks for, in order."
    )

    @classmethod
    def from_dto(cls, r: Any) -> QualityReportResponse:
        from civex.domain.quality import ISSUES

        def example(e: Any) -> QualityExampleResponse:
            return QualityExampleResponse(
                record_id=e.record_id, record_name=e.record_name, message=e.message
            )

        return cls(
            records=r.records,
            records_with_issues=r.records_with_issues,
            kinds=[
                QualityKindResponse(
                    schema_name=k.schema,
                    schema_label=k.schema_label,
                    records=k.records,
                    records_with_issues=k.records_with_issues,
                    issues=[
                        QualityIssueResponse(
                            issue=i.issue,
                            field=i.field,
                            field_label=i.field_label,
                            count=i.count,
                            examples=[example(e) for e in i.examples],
                            filter=i.filter,
                        )
                        for i in k.issues
                    ],
                    blanks=[
                        QualityBlanksResponse(
                            field=b.field,
                            field_label=b.field_label,
                            required=b.required,
                            blank=b.blank,
                            filter=b.filter,
                        )
                        for b in k.blanks
                    ],
                )
                for k in r.kinds
            ],
            issues=[
                QualityIssueKindResponse(
                    name=i.name, label=i.label, description=i.description
                )
                for i in ISSUES.values()
            ],
        )


class QualityFindingResponse(BaseModel):
    record_id: str = Field(description="The record.")
    record_name: str | None = Field(description="Its name, as lists show it.")
    schema_name: str = Field(description="Its kind.")
    field: str = Field(description="The field (or key) the issue is in.")
    message: str = Field(description="What is wrong, in plain words.")


class QualityRecordsResponse(BaseModel):
    items: list[QualityFindingResponse] = Field(description="This page of records.")
    total: int = Field(description="How many records have the issue.")
    offset: int = Field(description="Where this page starts.")
    limit: int = Field(description="The most records on a page.")


class FieldCheckRequest(BaseModel):
    restrictions: dict[str, Any] | None = Field(
        default=None,
        description="The rules the field would have (omitted: as they are now).",
    )
    required: bool | None = Field(
        default=None, description="Whether it would be required (omitted: as now)."
    )
    deleting: bool = Field(
        default=False,
        description="Count the records that hold a value for the field "
        "(what deleting it would take with it) instead.",
    )


class FieldCheckResponse(BaseModel):
    schema_name: str = Field(description="The kind of record.")
    field: str = Field(description="The field.")
    breaks_rule: int = Field(
        description="How many records hold a value those rules refuse."
    )
    blank: int = Field(
        description="How many leave the field empty, when it would be required."
    )
    holding: int = Field(
        default=0,
        description="How many records hold a value for the field (when asked about deleting it).",
    )
    partial: bool = Field(
        default=False,
        description="This copy holds only some of the records, so the counts "
        "are for those and the server may find more.",
    )
    examples: list[QualityExampleResponse] = Field(
        description="A few of those records (at most 5)."
    )

    @classmethod
    def from_dto(cls, c: Any) -> FieldCheckResponse:
        return cls(
            schema_name=c.schema,
            field=c.field,
            breaks_rule=c.breaks_rule,
            blank=c.blank,
            holding=c.holding,
            partial=c.partial,
            examples=[
                QualityExampleResponse(
                    record_id=e.record_id, record_name=e.record_name, message=e.message
                )
                for e in c.examples
            ],
        )


class RecordPointsRequest(RecordQueryRequest):
    """Where the records a query lists are, for a map. `schema_name` is
    required (the kind listed); `collection` may be left out for every
    collection."""

    field: str = Field(description="The location (geo) field to map.")
    field_schema: str | None = Field(
        default=None,
        description="The kind whose field it is, when it is a kind above "
        "'schema_name' (each record is then placed where the record above it "
        "is). Left out: the listed kind's own field, else the nearest kind "
        "above that has one by that name.",
    )
    limit: int = Field(
        default=POINTS_DEFAULT_LIMIT,
        description="The most records returned (oldest first); past it the "
        "answer is 'truncated' and 'total' says how many there are.",
    )


class RecordPointResponse(BaseModel):
    id: str = Field(description="The record's id.")
    name: str | None = Field(description="The record's name, as lists show it.")
    geometry: dict[str, Any] = Field(
        description="The field's value: a GeoJSON geometry in WGS84 ([lon, lat])."
    )


class RecordPointsResponse(BaseModel):
    schema_name: str = Field(description="The kind whose field was mapped.")
    field: str = Field(description="The field mapped.")
    points: list[RecordPointResponse] = Field(
        description="One per record with a value, oldest first."
    )
    total: int = Field(description="How many listed records have a value.")
    truncated: bool = Field(description="Whether some were left out ('limit').")
    limit: int = Field(description="The most records returned.")

    @classmethod
    def from_dto(cls, r: RecordPoints) -> "RecordPointsResponse":
        return cls(
            schema_name=r.schema,
            field=r.field,
            points=[
                RecordPointResponse(id=str(p.id), name=p.name, geometry=p.geometry)
                for p in r.points
            ],
            total=r.total,
            truncated=r.truncated,
            limit=r.limit,
        )


class SummaryGroupColumnResponse(BaseModel):
    key: str = Field(description="The grouping as asked for, e.g. 'site.region'.")
    field: str = Field(description="The field's name.")
    schema_name: str = Field(description="The kind of record whose field it is.")
    label: str = Field(description="The column's heading.")
    type: str = Field(description="The field's type.")
    bucket: str | None = Field(description="The period a date is grouped by.")
    bin: float | None = Field(description="The width of a number's ranges.")
    unit: str | None = Field(description="The field's unit, if it has one.")


class SummaryMeasureColumnResponse(BaseModel):
    key: str = Field(description="The measure as asked for, e.g. 'mean:depth'.")
    measure: str = Field(description="count, filled, distinct, min, max, mean or sum.")
    label: str = Field(description="The column's heading.")
    field: str | None = Field(description="The field's name (none for count).")
    schema_name: str | None = Field(description="The kind of record whose field it is.")
    type: str | None = Field(description="The field's type.")
    unit: str | None = Field(
        description="The unit of a smallest, largest, average or total."
    )


class SummaryGroupValueResponse(BaseModel):
    value: Any = Field(
        description="What the records hold: a number, text, true/false, a record "
        "id, or a period such as '2019-06'. Null for the records with no value."
    )
    label: str = Field(description="How the value reads.")
    lower: Any = Field(
        default=None,
        description="Where a range or period starts (a number, or an ISO date).",
    )
    upper: Any = Field(
        default=None,
        description="Where a range or period ends (not included).",
    )
    precision: str | None = Field(
        default=None,
        description="Set when a date is less precise than the period grouped by: "
        "'year' (only the year is known) or 'month'.",
    )


class SummaryRowResponse(BaseModel):
    groups: list[SummaryGroupValueResponse] = Field(
        description="The group's value for each grouping, in order."
    )
    values: list[Any] = Field(description="Each measure's value, in order.")
    where: dict[str, Any] | None = Field(
        description="A filter tree listing exactly this group's records (add it "
        "to the query's filter), or null when a filter can't say it (an item "
        "of a list)."
    )


class RecordSummaryResponse(BaseModel):
    schema_name: str = Field(description="The kind of record summarised.")
    group_columns: list[SummaryGroupColumnResponse] = Field(
        description="The groupings, in order."
    )
    measure_columns: list[SummaryMeasureColumnResponse] = Field(
        description="The measures, in order."
    )
    rows: list[SummaryRowResponse] = Field(
        description="One per group, ordered by the groupings' values (no value last)."
    )
    total: list[Any] = Field(
        description="Each measure over every record listed, each counted once."
    )
    truncated: bool = Field(description="Whether there were more groups than 'limit'.")
    limit: int = Field(description="The most groups returned.")
    timezone: str | None = Field(
        description="The zone dates and times were grouped in, when any were."
    )

    @classmethod
    def from_dto(cls, r: Any) -> RecordSummaryResponse:
        return cls(
            schema_name=r.schema,
            group_columns=[
                SummaryGroupColumnResponse(
                    key=c.key,
                    field=c.field,
                    schema_name=c.schema,
                    label=c.label,
                    type=c.dtype,
                    bucket=c.bucket,
                    bin=c.bin,
                    unit=c.unit,
                )
                for c in r.group_columns
            ],
            measure_columns=[
                SummaryMeasureColumnResponse(
                    key=c.key,
                    measure=c.measure,
                    label=c.label,
                    field=c.field,
                    schema_name=c.schema,
                    type=c.dtype,
                    unit=c.unit,
                )
                for c in r.measure_columns
            ],
            rows=[
                SummaryRowResponse(
                    groups=[
                        SummaryGroupValueResponse(
                            value=g.value,
                            label=g.label,
                            lower=g.lower,
                            upper=g.upper,
                            precision=g.precision,
                        )
                        for g in row.groups
                    ],
                    values=row.values,
                    where=row.where,
                )
                for row in r.rows
            ],
            total=r.total,
            truncated=r.truncated,
            limit=r.limit,
            timezone=r.timezone,
        )


class MoveRecordsRequest(RecordSelectionRequest):
    """Which records to move (each with everything beneath it), and where to."""

    to: str = Field(description="The collection to move them to.")
    parent: str | None = Field(
        default=None,
        description="The record (id or prefix) in that collection they go inside. "
        "Omit to put them at its top level.",
    )


class RecordDeletePreviewResponse(BaseModel):
    """What deleting some records would take. They go to Recently Deleted, so
    the delete can be undone and a plain confirmation is enough."""

    chosen: int = Field(description="Live records chosen.")
    records: int = Field(
        description="Records that would go in all, with everything beneath them."
    )
    cascading: int = Field(
        description="Records that go only because they sit beneath a chosen one."
    )


class RecordMovePlanResponse(BaseModel):
    """What a move would do. `problems` says, in plain words, why it can't be
    done; it is empty when `can_move`."""

    collection: str = Field(description="Where the records would go.")
    collection_id: str
    parent_id: str | None = Field(
        default=None, description="The record they would sit inside, if any."
    )
    parent_name: str | None = None
    roots: int = Field(description="Chosen records that would move.")
    records: int = Field(
        description="Records that would move in all, with everything beneath them."
    )
    skipped: int = Field(description="Chosen records already where they would go.")
    sources: list[str] = Field(description="The collections they would leave.")
    problems: list[str]
    can_move: bool

    @classmethod
    def from_dto(cls, dto: RecordMovePlanDTO) -> RecordMovePlanResponse:
        return cls(**dto.to_dict())


class MoveRecordsResponse(BaseModel):
    roots: int = Field(description="Chosen records moved.")
    records: int = Field(
        description="Records moved in all, with everything beneath them."
    )
    collection: str = Field(description="Where they are now.")
    stopped: bool = Field(
        default=False,
        description="Stopped by the person (`X-Civex-Progress` cancel) before "
        "it was done: `records` is what moved, and stays moved.",
    )
    problem: str | None = Field(
        default=None,
        description="Why it stopped when a later chunk could not go ahead.",
    )


class BulkEditRequest(RecordSelectionRequest):
    """Which records to edit, and the fields to set on every one of them."""

    changes: dict[str, Any] = Field(
        description="Field name -> the value every chosen record gets, as a "
        "record's data holds it (null clears the field). A record's own fields "
        "only: an inherited field's value is on the record above."
    )


class BulkEditSkipResponse(BaseModel):
    record_id: str
    name: str | None = Field(default=None, description="The record's name.")
    reason: str = Field(description="Why it is left as it is, in plain words.")


class BulkEditPlanResponse(BaseModel):
    """What a bulk edit would do. A record takes every change or none; the
    ones that can't are skipped (counted exactly, the first 200 named) and
    the rest go ahead."""

    fields: list[str] = Field(description="The fields being set or cleared.")
    records: int = Field(description="Chosen records (live ones).")
    changing: int = Field(description="Records that would change.")
    unchanged: int = Field(description="Records that already hold every value.")
    skipped: int = Field(description="Records that can't take the change.")
    skipped_records: list[BulkEditSkipResponse] = Field(
        description="The first of the skipped records, each with why."
    )
    runs: int = Field(description="Workflow runs the edit would start.")
    workflows: list[str] = Field(description="The workflows those runs are of.")
    automation_paused: bool = Field(
        description="Automation is paused, so no runs would start."
    )
    can_apply: bool = Field(description="True when any record would change.")

    @classmethod
    def from_dto(cls, dto: RecordBulkEditPlanDTO) -> BulkEditPlanResponse:
        return cls(**dto.to_dict())


class BulkEditResponse(BaseModel):
    changed: int = Field(description="Records changed.")
    unchanged: int = Field(description="Records that already held every value.")
    skipped: int = Field(description="Records left as they were.")
    skipped_records: list[BulkEditSkipResponse] = Field(
        description="The first of the skipped records, each with why."
    )
    runs: int = Field(description="Workflow runs queued.")
    stopped: bool = Field(
        default=False,
        description="It was asked to stop before it had gone through every "
        "record. What it changed stays; sending the same request again "
        "finishes it (records that already hold the values are passed over).",
    )

    @classmethod
    def from_dto(
        cls, dto: RecordBulkEditResultDTO, stopped: bool = False
    ) -> BulkEditResponse:
        return cls(**dto.to_dict(), stopped=stopped)


class RecordLabelsRequest(BaseModel):
    ids: list[str] = Field(
        max_length=200,
        description="Record ids to look up. Anything that isn't a record is skipped.",
    )


class RecordLabelResponse(BaseModel):
    id: str
    schema_name: str = Field(description="The record's schema.")
    natural_name: str | None = Field(
        description=(
            "The record's name as it is now: its schema's display template "
            "applied to its current values. Null when nothing in it can name it."
        )
    )
    deleted: bool = Field(
        description="True for a record in Recently Deleted (it can still be restored)."
    )
    deleted_at: datetime | None = Field(
        default=None, description="When it was deleted; null for a live record."
    )


class ReferrerGroupResponse(BaseModel):
    dataset_id: str = Field(description="Id of the collection the referrers live in.")
    collection: str = Field(description="Name of that collection.")
    schema_name: str = Field(
        description="Schema of the referring records; it owns the field."
    )
    field_name: str = Field(
        description="The reference field that points at the record."
    )
    dtype: str = Field(description="'reference' or 'reference_list'.")
    count: int = Field(
        description="Live records of this schema, in this collection, referencing it."
    )

    @classmethod
    def from_dto(cls, dto: ReferrerGroupDTO) -> "ReferrerGroupResponse":
        return cls(
            dataset_id=str(dto.dataset_id),
            collection=dto.dataset_name,
            schema_name=dto.schema_name,
            field_name=dto.field_name,
            dtype=dto.dtype,
            count=dto.count,
        )


class DeletedFieldValue(BaseModel):
    id: str = Field(description="The deleted field's id.")
    name: str
    label: str = Field(description="Its display name.")
    dtype: str
    schema_name: str = Field(
        description="The schema it was defined on, which is where to restore it."
    )
    deleted_at: datetime | None = Field(
        default=None, description="When the field was deleted."
    )
    value: Any = Field(
        description="What this record still holds for it; back in `data` once "
        "the field is restored."
    )


class RecordSyncResponse(BaseModel):
    state: str = Field(
        description="not_connected, held_here, synced, pending, first_upload, "
        "refused, unfit or conflict."
    )
    remote: str | None = Field(default=None, description="The authority's address.")
    pending: int = Field(default=0, description="Changes not yet sent.")
    seeding: int = Field(
        default=0, description="Changes waiting on an unfinished first upload."
    )
    hub_seq: int | None = Field(
        default=None, description="The authority's number for its latest change."
    )
    synced_at: str | None = Field(
        default=None, description="When that change was made."
    )
    message: str | None = Field(default=None, description="Why a change was refused.")
    conflict_id: str | None = Field(
        default=None, description="The conflict or refusal to review."
    )
    files: int = Field(default=0, description="Files this record cites.")
    files_waiting: int = Field(
        default=0, description="Of those, files the authority hasn't got."
    )


class RecordResponse(BaseModel):
    id: str
    dataset_id: str
    schema_name: str
    parent_record_id: str | None
    data: dict[str, Any]
    natural_name: str | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = Field(
        default=None,
        description="When this record was soft-deleted. Null means live.",
    )
    reference_labels: dict[str, str | None] | None = Field(
        default=None,
        description=(
            "For every reference/reference_list value on this record, the "
            "target record's id mapped to its natural_name (null if the "
            "target has none). Lets clients render a reference as a link "
            "with a readable label without a lookup per value."
        ),
    )
    collection: str | None = Field(
        default=None,
        description="Name of the collection this record lives in.",
    )
    reference_collections: dict[str, str] | None = Field(
        default=None,
        description=(
            "For reference/reference_list targets that live in a different "
            "collection (a global one), the target's id mapped to that "
            "collection's name. Targets in the record's own collection are "
            "left out."
        ),
    )
    child_counts: dict[str, int] | None = Field(
        default=None,
        description="Only when requested ('child_counts=true'): how many live "
        "child records this record has, per child schema name.",
    )
    derived: dict[str, Any] | None = Field(
        default=None,
        description="Values this record's own 'data' doesn't hold, keyed by "
        "column: its formula fields, worked out when read (always), and, "
        "when 'columns' were requested, fields inherited from an ancestor "
        "record and 'ref_field.target_field' joins.",
    )
    formula_errors: dict[str, str] | None = Field(
        default=None,
        description="For a formula field left blank because it can't be worked "
        "out for this record (divided by zero, a value of the wrong kind), "
        "why, by field name. Null when every formula worked.",
    )
    ancestors: list[RecordRef] | None = Field(
        default=None,
        description="Only on a single-record fetch: the parent chain, root "
        "first, for breadcrumbs.",
    )
    deleted_above: list[RecordRef] | None = Field(
        default=None,
        description="Only on a single-record fetch of a live record: the deleted "
        "records directly above it, topmost first. Not empty means it is out of "
        "sight (nothing above it lists it); POST /records/{id}/restore-above "
        "brings them back.",
    )
    deleted_fields: list[DeletedFieldValue] | None = Field(
        default=None,
        description="Values this record still holds for fields that have been "
        "deleted from its schema. Nothing is lost: restoring the field "
        "(`POST /schemas/{schema_name}/fields/{id}/restore`) puts each back in "
        "`data`. Null when there are none.",
    )
    open_notes: int | None = Field(
        default=None,
        description="How many threads of notes on this record are not yet "
        "resolved (GET /records/{record_id}/notes lists them).",
    )
    latest_note: str | None = Field(
        default=None,
        description="The first line of the latest thread not yet resolved; "
        "null when none is open.",
    )

    @classmethod
    def from_dto(cls, dto: RecordDTO) -> RecordResponse:
        return cls(
            id=str(dto.id),
            dataset_id=str(dto.dataset_id),
            schema_name=dto.schema_name,
            parent_record_id=str(dto.parent_record_id)
            if dto.parent_record_id
            else None,
            data=dto.data,
            natural_name=dto.natural_name,
            created_at=dto.created_at,
            updated_at=dto.updated_at,
            deleted_at=dto.deleted_at,
            reference_labels=dto.reference_labels,
            collection=dto.dataset_name,
            reference_collections=dto.reference_collections,
            child_counts=dto.child_counts,
            derived=dto.derived,
            formula_errors=dto.formula_errors,
            deleted_fields=[DeletedFieldValue(**d) for d in dto.deleted_fields]
            if dto.deleted_fields
            else None,
            open_notes=dto.open_notes,
            latest_note=dto.latest_note,
        )


class PaginatedRecordResponse(BaseModel):
    items: list[RecordResponse]
    total: int
    offset: int
    limit: int
    # True when `total` is the planner's estimate (`estimate=true` on
    # PostgreSQL); false when it is exact.
    total_estimated: bool = False
    # Opaque; pass as `cursor` for the page after this one. None on the last
    # page, and on an offset page past the first (offset paging has none).
    next_cursor: str | None = None


class RecordsCountResponse(BaseModel):
    count: int
    # True when `count` is the planner's estimate, not an exact count.
    estimated: bool


class CreateRecordRequest(BaseModel):
    schema_name: str
    data: dict[str, Any] = {}
    parent_record_id: str | None = None


class UpdateRecordRequest(BaseModel):
    data: dict[str, Any] = Field(
        description="The record's whole data, by field name: a field left out "
        "is cleared. With `merge`, only the fields to change."
    )
    merge: bool = Field(
        default=False,
        description="Change only the fields in `data` (null clears one); every "
        "other field keeps the value it holds when the change is applied.",
    )
    base: dict[str, Any] | None = Field(
        default=None,
        description="With `merge`: what the fields named here held when the "
        "edit began (as read; null for empty). If one of them has changed since "
        "to something other than the edit's value, nothing is saved and the "
        "answer is 409 `conflict_moved` with `current`, those fields' values now.",
    )


# --- Files ---


class FileRefResponse(BaseModel):
    sha256: str
    filename: str
    size: int
    volume: str = "default"
    media_type: str = Field(
        default="application/octet-stream",
        description="The file's media (MIME) type, judged by its name when stored.",
    )

    @classmethod
    def from_ref(cls, ref: Any) -> FileRefResponse:
        return cls(
            sha256=ref.sha256,
            filename=ref.filename,
            size=ref.size,
            volume=ref.volume,
            media_type=ref.media_type,
        )


class VolumeStatsResponse(BaseModel):
    unused_files: int = Field(
        default=0,
        description="Files on the volume that nothing uses; garbage collection can reclaim them.",
    )
    unused_bytes: int = 0
    history_files: int = Field(
        default=0,
        description="Files kept only because a workflow run took them as an input.",
    )
    history_bytes: int = 0
    shared_files: int = Field(
        default=0,
        description="Files the records of more than one collection use (each "
        "collection counts them), so collections' shares overlap by these.",
    )
    shared_bytes: int = 0
    name: str = Field(
        description="The volume's permanent key: what every other reference to it uses."
    )
    label: str = Field(
        default="",
        description="What the volume is called (its name until it is renamed).",
    )
    path: str
    allocated_gb: float | None
    civex_used_bytes: int | None
    disk_free_bytes: int | None
    disk_total_bytes: int | None
    available: bool = Field(
        description="True if the volume's files can be read right now (online, read-only or retired)."
    )
    state: str = Field(
        description=(
            "online, offline (path not there, e.g. drive unplugged), wrong_drive "
            "(something else is mounted there), readonly or retired."
        )
    )
    reason: str = Field(
        description="What civex expected versus what it found; empty when online."
    )
    fix: str = Field(
        description="A plain-language next step for an offline or wrong-drive volume; empty otherwise."
    )
    warning: bool
    in_queue: bool
    network: bool = Field(
        default=False, description="The volume's folder is on a network drive."
    )
    kind: str = Field(
        default="store",
        description="store: Civex keeps files here. tracked: a drive whose "
        "files Civex uses where they are and never changes (see /tracked-drives).",
    )
    folders: list[str] = Field(
        default_factory=list,
        description="A tracked drive's tracked folders, from its root.",
    )


class PlacementResponse(BaseModel):
    collection_id: str = Field(
        description="Id of the collection this placement is for."
    )
    collection_name: str | None = Field(
        description="The collection's name, or null if it no longer exists."
    )
    volume: str = Field(description="The collection's home volume.")
    on_unavailable: str = Field(
        description=(
            "spill: use the general write queue when the home volume can't take a "
            "file. fail: refuse the upload instead."
        )
    )


class SetPlacementRequest(BaseModel):
    volume: str = Field(description="Name of the volume that becomes the home.")
    on_unavailable: str = Field(default="spill", description="spill (default) or fail.")


class DirectoryEntryResponse(BaseModel):
    name: str
    path: str = Field(description="Absolute path of the folder.")


class FileCopyResponse(BaseModel):
    volume: str
    path: str = Field(description="Where the object is, or would be, on that volume.")
    present: bool | None = Field(
        description="True if it is there; null if it is recorded there but the volume can't be checked now."
    )
    state: str = Field(
        description="The volume's state: online, offline, wrong_drive, readonly or retired."
    )
    network: bool = Field(description="The volume is on a network drive.")
    records: int = Field(
        default=0,
        description="Live records whose file is this copy (each points at one).",
    )


class CollectionUseResponse(BaseModel):
    id: str
    name: str | None = Field(description="Null if the collection no longer exists.")
    records: int = Field(description="Records in that collection that use the file.")


class RecordUseResponse(BaseModel):
    id: str
    name: str = Field(description="The record's name, as the app shows it.")
    collection: str | None = Field(description="The collection it is in.")
    trail: list[str] = Field(
        description="The names of the records above it, outermost first."
    )


class FileInfoResponse(BaseModel):
    sha256: str
    size: int | None = Field(description="Size in bytes, if known.")
    copies: list[FileCopyResponse] = Field(
        description="Every place the content is, or is recorded to be."
    )
    records: int = Field(
        description="Live records that use this file, across all collections."
    )
    deleted_records: int = Field(
        default=0,
        description="Deleted records that still reference it: they keep it "
        "while they can be restored, but don't count as using it.",
    )
    jobs: int = Field(description="Workflow runs that took it as an input.")
    releases: list[str] = Field(
        default_factory=list,
        description="The releases that keep it, by name: it stays while any "
        "of them does, and yanking them gives it up.",
    )
    collections: list[CollectionUseResponse]
    uses: list[RecordUseResponse] = Field(
        default_factory=list,
        description="The live records that use it, named, with the records "
        "above each (at most 200; `records` is the full count).",
    )


class StorageLocationResponse(BaseModel):
    label: str
    path: str
    kind: str = Field(description="project, home or drive.")
    free_bytes: int | None = Field(
        description="Free space; null if unknown, and not read for network drives."
    )
    total_bytes: int | None
    network: bool = Field(description="True for a drive that lives on another machine.")
    source: str | None = Field(
        description="Where a network drive really lives, e.g. nas:/export."
    )


class DirectoryListingResponse(BaseModel):
    path: str = Field(description="The folder that was listed, as an absolute path.")
    parent: str | None = Field(description="Its parent folder; null at the top.")
    entries: list[DirectoryEntryResponse] = Field(
        description="The folders directly inside it (never files)."
    )
    truncated: bool = Field(
        description="True if there were more folders than are shown."
    )
    locations: list[StorageLocationResponse] = Field(
        description="Places to start browsing from: the project, home and mounted drives."
    )
    hint: str | None = Field(
        default=None,
        description=(
            "Why a drive might be missing from `locations`, where the platform has a "
            "known reason (for example a Windows drive not yet mounted under WSL)."
        ),
    )


class PathInspectionResponse(BaseModel):
    path: str
    exists: bool
    is_dir: bool
    writable: bool
    will_create: bool = Field(
        description="The folder doesn't exist and would be created."
    )
    inside_project: bool
    same_disk_as_project: bool | None
    free_bytes: int | None
    total_bytes: int | None
    existing_volume: str | None = Field(
        description="The configured volume already at this path, if any."
    )
    marker_volume: str | None = Field(
        description="The configured volume whose drive this is, if any."
    )
    has_civex_data: bool
    is_network: bool = Field(description="The folder is on a network filesystem.")
    problems: list[str] = Field(description="Reasons it can't be added as a volume.")
    warnings: list[str] = Field(
        description="Things to know; they don't block adding it."
    )


class CreateFolderRequest(BaseModel):
    parent: str = Field(description="Absolute path of the folder to create it in.")
    name: str = Field(description="Name of the new folder (no slashes).")


class CreateFolderResponse(BaseModel):
    path: str


class CollectionVolumeShareResponse(BaseModel):
    volume: str
    files: int = Field(description="Files of the collection on this volume.")
    bytes: int
    shared_files: int = Field(
        description="Of those, files another collection's records use too (the "
        "same copies, counted under each collection)."
    )
    shared_bytes: int = Field(default=0, description="The size of those files.")
    state: str = Field(
        description="The volume's state now: online, offline, wrong_drive, readonly or retired."
    )
    available: bool = Field(description="Whether the volume can be read right now.")


class CollectionStorageResponse(BaseModel):
    collection_id: str
    files: int = Field(description="Distinct files the collection's records use.")
    bytes: int = Field(description="Total size of the files the catalog knows.")
    volumes: list[CollectionVolumeShareResponse] = Field(
        description="Each volume that holds some of them, largest first."
    )
    unlocated_files: int = Field(
        description="Files records use that the catalog doesn't place on any volume."
    )
    unlocated_place: str = Field(
        default="missing",
        description="Where those are: `server` (this project follows one, so "
        "they are only there) or `missing`.",
    )


class TransferRequest(BaseModel):
    kind: str = Field(
        description="drain: move everything off the `sources` volumes. consolidate: move the files of the `collection_ids` collections."
    )
    targets: list[str] = Field(
        description="Volumes to put the files on, in order of preference: a file goes to the first that is usable and has room."
    )
    sources: list[str] = Field(
        default_factory=list, description="drain: the volumes to empty."
    )
    collection_ids: list[str] = Field(
        default_factory=list, description="consolidate: ids of the collections to move."
    )
    verify: str = Field(
        default="copy",
        description=(
            "copy: each file is hashed as it is copied and must match its recorded "
            "hash. full: the copy is also read back and hashed (about twice the reading)."
        ),
    )
    freeze_sources: bool = Field(
        default=True,
        description=(
            "drain: make the sources read-only while it runs, so new uploads don't "
            "keep landing on them, and put them back afterwards."
        ),
    )


class TargetShareResponse(BaseModel):
    volume: str
    files: int = Field(description="About how many files would go to this target.")
    bytes: int
    free_bytes: int | None = Field(
        description="Room the target has; null if it can't be read now."
    )


class TransferPlanResponse(BaseModel):
    files: int = Field(
        description="Files that would be moved (from the catalog, so close, not exact)."
    )
    bytes: int
    already_there: int = Field(description="Files already on a target, left alone.")
    copied: int = Field(
        description="Of `files`, those copied rather than moved: the drive they "
        "come from is the home of another collection that uses them, and keeps "
        "its copy."
    )
    copied_bytes: int
    targets: list[TargetShareResponse]
    problems: list[str] = Field(description="Reasons the transfer can't start.")
    warnings: list[str] = Field(description="Things worth knowing; they don't stop it.")
    can_proceed: bool


class TransferProgressResponse(BaseModel):
    files_total: int
    files_done: int
    files_skipped: int = Field(description="Already on a target.")
    files_failed: int
    bytes_total: int
    bytes_done: int
    current: str | None = Field(
        description="The file being copied (a hash prefix), if any."
    )
    current_bytes: int = Field(
        description="Bytes of the current file copied so far; add to bytes_done for a smooth bar."
    )
    current_total: int
    rate_bytes_per_second: float
    eta_seconds: float | None
    message: str


class TransferFailureResponse(BaseModel):
    sha256: str
    volume: str = Field(description="Where the file is (and stays).")
    reason: str


class TransferResponse(BaseModel):
    id: str
    kind: str
    status: str = Field(
        description="running, paused, completed, failed, cancelled or interrupted (the process died; resumable)."
    )
    spec: TransferRequest
    plan: TransferPlanResponse | None
    progress: TransferProgressResponse
    failures: list[TransferFailureResponse] = Field(
        description="Files that couldn't be moved (the first few hundred)."
    )
    failures_total: int
    pause_reason: str | None
    auto_resume: bool = Field(
        description="Paused only because a volume stopped answering, and will carry on by itself when it does."
    )
    error: str | None
    control: str | None = Field(
        description="A pause or cancel asked for and not yet acted on."
    )
    frozen: dict[str, str] = Field(
        description="Volumes made read-only for the duration, and what each was before."
    )
    live: bool = Field(description="Running on a thread of this server right now.")
    created_at: str | None
    started_at: str | None
    finished_at: str | None
    updated_at: str | None


class AddVolumeRequest(BaseModel):
    name: str
    path: str
    allocated_gb: float | None = None
    add_to_queue: bool = Field(
        default=False,
        description=(
            "Also put the volume in the general write queue. Leave false for a "
            "volume that only homes particular collections."
        ),
    )


class UpdateVolumeRequest(BaseModel):
    label: str | None = Field(
        default=None,
        description=(
            "Rename the volume: its new display name. Only the label changes; the "
            "volume's `name` (its permanent key) stays. Unique among volumes, "
            "ignoring case. The volume's own name clears the label."
        ),
    )
    path: str | None = None
    allocated_gb: float | None = None
    clear_allocation: bool = False
    state: str | None = Field(
        default=None,
        description="active, readonly (readable, never written to) or retired.",
    )


class SetQueueRequest(BaseModel):
    queue: list[str]


class GCRequest(BaseModel):
    apply: bool = Field(
        default=False,
        description="Actually delete collectible objects. False (default) only reports what would be deleted.",
    )
    grace_days: int = Field(
        default=14,
        ge=0,
        description="Skip unreferenced objects written more recently than this many days.",
    )
    volume: str | None = Field(
        default=None,
        description="Only collect objects stored on this volume. Omit to clean up every volume.",
    )
    rebuild_refs: bool = Field(
        default=False,
        description="Recompute the file-reference table from every record and job before collecting. Normally unnecessary; use if the table may have drifted.",
    )


class StoredObjectResponse(BaseModel):
    sha256: str = Field(description="Content hash identifying the object.")
    volume: str = Field(description="Volume the object was found on.")
    size: int = Field(description="Object size in bytes.")
    mtime: float = Field(description="Unix timestamp the object was written.")


class GCReportResponse(BaseModel):
    dry_run: bool = Field(description="True if no objects were actually deleted.")
    grace_days: int
    scanned: int = Field(description="Total objects found in the store.")
    referenced: int = Field(
        description="Distinct content hashes reachable from a live record or workflow job."
    )
    protected_by_grace: int = Field(
        description="Unreferenced objects skipped for being younger than the grace period."
    )
    deleted_count: int = Field(
        description="Objects deleted (or, if dry_run, collectible)."
    )
    deleted_bytes: int
    deleted: list[StoredObjectResponse]
    volume: str | None = Field(
        default=None,
        description="The volume this pass was limited to, or null for every volume.",
    )
    stale_scratch_removed: int = Field(
        description="Abandoned upload scratch files (from an interrupted "
        "streamed upload) removed, or if dry_run, collectible."
    )


# --- Workflows ---


class WorkflowInputResponse(BaseModel):
    type: str
    label: str | None
    description: str | None
    default: Any = Field(
        None, description="For a `value` input: what it is when nobody gives one."
    )


class WorkflowResponse(BaseModel):
    name: str
    description: str | None
    steps: int
    filename: str
    stem: str
    record_schema: str | None = None
    inputs: dict[str, WorkflowInputResponse] | None = None
    enabled: bool = Field(
        True,
        description="Whether its triggers start runs. Off, it runs only when "
        "someone starts or tries it.",
    )
    runs_on: list[str] = Field(
        default_factory=list,
        description="What starts it by itself, one line each "
        '("record_created on sample (site)"); empty if only run by hand.',
    )
    stopped: str | None = Field(
        default=None,
        description='Why the host no longer starts it by itself ("Stopped after '
        '5 failures"), until `POST /workflows/{stem}/start-again`; null while '
        "it starts as usual.",
    )
    cant_read: str | None = Field(
        default=None,
        description="Set when this civex can't read the workflow (an older or "
        "newer format, a mistake in it): the first problem, in one line. Such a "
        "workflow is listed and opens as text so it can be fixed, but never runs.",
    )


class WorkflowTriggerResponse(BaseModel):
    schema_name: str | None = Field(
        default=None,
        description="The kind of record whose change starts it (record_created, "
        "record_updated); none for workflow_finished.",
    )
    fields: list[str] | None = None
    workflow: str | None = Field(
        default=None,
        description="workflow_finished: the workflow whose finishing starts it.",
    )
    when: str | None = Field(
        default=None,
        description='workflow_finished: "succeeded" (only after it succeeds) or '
        '"finished" (after it ends either way).',
    )


# Readable-summary counterpart to the raw YAML `content` — lets the UI
# render steps/inputs/outputs without parsing YAML client-side.
class WorkflowStepResponse(BaseModel):
    id: str
    plugin: str
    config: dict
    inputs: dict[str, str]  # input_name -> "step_id.output_name"
    condition: str | None = None
    run: dict | None = Field(
        default=None,
        description="For a step that is a program: its `run:` block (script or "
        "image, cmd, params, outputs, files, setup, cache).",
    )


class WorkflowTypesResponse(BaseModel):
    language: str
    source: str


class WorkflowDetailResponse(BaseModel):
    name: str
    description: str | None
    steps: int
    filename: str
    stem: str
    record_schema: str | None = None
    inputs: dict[str, WorkflowInputResponse] | None = None
    cant_read: str | None = Field(
        default=None,
        description="Set when this civex can't read the workflow (an older or "
        "newer format, a mistake in it): the first problem, in one line. Such a "
        "workflow is listed and opens as text so it can be fixed, but never runs.",
    )
    content: str  # raw YAML
    step_list: list[WorkflowStepResponse] = []
    triggers: dict[str, WorkflowTriggerResponse] | None = None
    places: list[str] = Field(
        default_factory=list,
        description="Where this version can run: `hub` and/or `computers`.",
    )
    batch: bool = False
    needs: dict | None = None
    enabled: bool = Field(
        True,
        description="Whether its triggers start runs. Off, it runs only when "
        "someone starts or tries it.",
    )
    version: int | None = Field(
        None, description="On a host: the library version this is."
    )
    newest_version: int | None = Field(
        None,
        description="On a host: the newest saved version, when it is not the "
        "one that runs (a device published it): offered as an update.",
    )


class WorkflowVersionRow(BaseModel):
    version: int
    by: str | None = None
    at: str | None = None
    runs: int | None = Field(None, description="Runs that used it; null: unknown.")


class WorkflowChangeRow(BaseModel):
    kind: str = Field(description="version (another version runs), on or off")
    from_version: int | None = None
    to_version: int | None = None
    by: str | None = None
    at: str | None = None


class WorkflowHistoryResponse(BaseModel):
    running: int = Field(description="The version that runs.")
    newest: int
    enabled: bool | None = None
    versions: list[WorkflowVersionRow]
    changes: list[WorkflowChangeRow]


class WorkflowRuleChoice(BaseModel):
    id: str
    name: str
    count: int | None = Field(None, description="How many people it holds.")


class WorkflowRule(BaseModel):
    key: str
    label: str
    help: str = Field(description="What choosing nothing means.")
    chosen: list[str]


class WorkflowRulesResponse(BaseModel):
    """The host's rules for a workflow (who may run it, whose runs wait for
    approval), with what each can name."""

    rules: list[WorkflowRule]
    choices: list[WorkflowRuleChoice]
    manage_url: str | None = None
    can_edit: bool


class WorkflowRulesRequest(BaseModel):
    chosen: dict[str, list[str]] = Field(
        description="Each rule's key and the ids chosen for it; a rule left out "
        "stays as it is."
    )


class WorkflowVersionFile(BaseModel):
    path: str = Field(description="Under the workflow's folder.")
    version: int
    text: str | None = Field(None, description="Null for a file that is not text.")
    sha256: str
    size: int


class WorkflowVersionResponse(BaseModel):
    version: int
    content: str
    files: list[WorkflowVersionFile]


class WorkflowUseRequest(BaseModel):
    version: int


class WorkflowSaveRequest(BaseModel):
    content: str  # raw YAML
    base_version: int | None = Field(
        None,
        description="On a host (workflows in the library): the version this "
        "edit started from. Refused (409) when a newer one has been saved.",
    )


class WorkflowEnabledRequest(BaseModel):
    enabled: bool = Field(description="On: its triggers start runs. Off: they don't.")
    base_version: int | None = Field(
        None, description="As for a save: refused (409) when it is not the newest."
    )


class WorkflowBinaryFile(BaseModel):
    path: str = Field(description="Under _civex.")
    size: int
    version: int | None = Field(None, description="On a host: the library version.")


class WorkflowFileSaved(BaseModel):
    path: str
    binary: bool = Field(
        description="Not editable text (decided by what the file holds): it can be "
        "downloaded, replaced or deleted, not edited."
    )
    size: int
    version: int | None = None


class WorkflowFilesResponse(BaseModel):
    folder: str = Field(
        description="The workflow's own folder under _civex (`steps/<name>/`): "
        "its files are checked out into each step's working directory."
    )
    files: list[str] = Field(
        description="Paths under _civex of the editable text files in it, as "
        "`/scripts/{path}` reads and saves them."
    )
    binaries: list[WorkflowBinaryFile] = Field(
        default_factory=list,
        description="Files in it that are not editable text (a JAR, a model: decided "
        "by what a file holds): `/files/{path}` downloads, replaces and deletes them.",
    )


class SourcesRequest(BaseModel):
    content: str = Field(description="The workflow's YAML: what is on screen.")
    step: int = Field(ge=0, description="The step (from 0) that is choosing.")
    record_id: str | None = Field(default=None, description="The sample record.")
    scripts: dict[str, str] = Field(default_factory=dict, max_length=20)
    want: str | None = Field(
        default=None, description="The kind the control needs: table, files or value."
    )
    values: dict[str, Any] = Field(
        default_factory=dict,
        max_length=20,
        description="The values the last Try was started with: what it kept "
        "is looked up for them.",
    )
    input: str | None = Field(
        default=None, description="For columns: the input of the step to read."
    )


class FilePreviewRequest(BaseModel):
    names: list[str] = Field(max_length=20, description="Example file names.")
    schema_name: str = Field(alias="schema", description="The kind of record saved.")
    match_on: str = Field(
        description="The field the key in a file's name is compared with."
    )
    pattern: str = Field(description="Takes the key out of a file name (one group).")
    workflow_schema: str = Field(
        default="",
        description="The kind the workflow runs on, whose latest record is the one saved inside.",
    )

    model_config = ConfigDict(populate_by_name=True)


class FilePreviewRow(BaseModel):
    name: str
    key: str | None = Field(description="The key its name holds; null: no match.")
    record_id: str | None = Field(
        description="The record it would go to; null: a new record."
    )
    record_name: str | None = None


class WorkflowScriptResponse(BaseModel):
    path: str = Field(description="Under _civex, as a step's `script:` names it.")
    content: str | None = Field(
        description="The file's text; null when there is no such file yet."
    )
    version: int | None = Field(
        None, description="On a host: the library version this is (0: none yet)."
    )


class WorkflowScriptSave(BaseModel):
    content: str
    base_version: int | None = Field(
        None, description="As for a save: refused (409) when it is not the newest."
    )


def _checked_scripts(given: dict[str, str]) -> dict[str, str]:
    """Step scripts sent with a trial: the paths and sizes a publish allows."""
    from civex.domain.library import SCRIPT, content_problem, name_problem

    for path, text in given.items():
        problem = name_problem(SCRIPT, path) or content_problem(SCRIPT, path, text)
        if problem:
            raise ValueError(problem)
    return given


class WorkflowTrialRequest(BaseModel):
    content: str = Field(
        description="The workflow's YAML: what is on screen, saved or not."
    )
    record_id: str = Field(description="The record to try it on (an id or prefix).")
    scripts: dict[str, str] = Field(
        default_factory=dict,
        max_length=20,
        description="Step scripts being edited and not saved yet ({path under "
        "_civex: text}); the trial runs these in place of the saved ones.",
    )

    @field_validator("scripts")
    @classmethod
    def _scripts_ok(cls, v: dict[str, str]) -> dict[str, str]:
        return _checked_scripts(v)


class MadeUpRecord(BaseModel):
    """A record that exists only for one trial: created inside the trial's
    rolled-back transaction, then tried on, so nothing of it is kept."""

    id: str = Field(
        description="An id for it, chosen by the caller and kept while it edits "
        "the record, so steps already tried on it can be reused."
    )
    collection: str = Field(description="The collection it is made up in.")
    schema_name: str
    data: dict[str, Any] = Field(default_factory=dict)
    parent_record_id: str | None = None


class WorkflowTrialManyRequest(BaseModel):
    content: str = Field(
        description="The workflow's YAML: what is on screen, saved or not."
    )
    record_ids: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="The records to try it on (ids or prefixes). Empty: the "
        "records of the kind it runs on that changed most recently.",
    )
    sample: int = Field(
        5, ge=1, le=10, description="How many records to take when none are named."
    )
    scripts: dict[str, str] = Field(
        default_factory=dict,
        max_length=20,
        description="Step scripts being edited and not saved yet ({path under "
        "_civex: text}); the trial runs these in place of the saved ones.",
    )
    only_step: str | None = Field(
        default=None,
        max_length=200,
        description="Run only this step, on the outputs of the earlier steps from "
        "the last Try (the steps before it that have none are run first).",
    )
    made_up: MadeUpRecord | None = Field(
        default=None,
        description="Try it on this record, made up for the trial and never "
        "kept, instead of `record_ids`. Its file values may name files already "
        "stored (`PUT /files/batch`).",
    )
    inputs: dict[str, list[FileRefResponse]] = Field(
        default_factory=dict,
        max_length=20,
        description="Files already stored (`PUT /files/batch`) for each `files` "
        "input it is started with, by input name. Where the host runs the "
        "trial, this is how files are given to it.",
    )
    values: dict[str, Any] = Field(
        default_factory=dict,
        max_length=20,
        description="The `value` inputs it is started with, by input name (a "
        "number, yes/no or text); one left out, or blank, takes its `default`.",
    )
    watch: str | None = Field(
        default=None,
        min_length=8,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="A token the page makes up to follow the test's steps while "
        "it runs: `GET /workflows/try-many/{watch}/steps`.",
    )

    @field_validator("scripts")
    @classmethod
    def _scripts_ok(cls, v: dict[str, str]) -> dict[str, str]:
        return _checked_scripts(v)


class LiveStepResponse(BaseModel):
    """A step of a test while it runs (`civex.workflows.live`)."""

    id: str
    state: str = Field(
        description="waiting, queued (no runner has taken it yet), preparing (its "
        "environment is being made), running, done, failed or skipped."
    )
    seconds: float | None = Field(
        default=None,
        description="How long it has been going, or took once it ended.",
    )
    log: list[str] = Field(
        default_factory=list,
        description="The last lines it printed, while it runs (at most 40).",
    )


class WorkflowSecretResponse(BaseModel):
    name: str = Field(description="What the steps see it as (an environment variable).")
    updated_at: str | None = Field(
        default=None, description="When its value was last set."
    )


class WorkflowSecretsResponse(BaseModel):
    secrets: list[WorkflowSecretResponse] = Field(
        default_factory=list,
        description="The secrets that have a value; never a value.",
    )


class WorkflowSecretValue(BaseModel):
    value: str = Field(
        min_length=1, max_length=16 * 1024, description="The value; never shown again."
    )


class TrialLiveResponse(BaseModel):
    record_id: str | None = Field(
        default=None, description="The record being tried now."
    )
    steps: list[LiveStepResponse] = Field(default_factory=list)


class TrialFieldChange(BaseModel):
    field: str = Field(description="The field's key.")
    label: str = Field(description="The field's name as people see it.")
    dtype: str | None = Field(
        None, description="The field's type; null for a value no field has."
    )
    before: Any = Field(None, description="The value before the run (null: none).")
    after: Any = Field(None, description="The value the run would leave.")
    clipped: bool = Field(
        False, description="A long value was cut short (text, or a long list)."
    )


class TrialFilePreview(BaseModel):
    """What a small file a trial would store looks like, inline: its first
    bytes as text, or a small raster image as a data URL."""

    kind: str = Field(description="text or image.")
    text: str | None = Field(None, description="For text: the file's first bytes.")
    data_url: str | None = Field(
        None, description="For an image: `data:image/...;base64,...`."
    )


class TrialRecordChange(BaseModel):
    record_id: str
    schema_name: str | None = None
    name: str | None = Field(None, description="The record's name.")
    action: str = Field(description="created, updated or deleted.")
    fields: list[TrialFieldChange] = Field(
        default_factory=list,
        description="The values that would differ; for a new record, those it sets "
        "(a file field's value is the file's name, size and hash).",
    )
    more_fields: int = Field(
        0, description="Changed values left out: only the first are listed."
    )
    previews: dict[str, TrialFilePreview] = Field(
        default_factory=dict,
        description="Small files the run would store, by sha256 (the `sha256` of "
        "the file value in `fields`): shown inline. A file with none has no preview.",
    )


class TrialFileNotHere(BaseModel):
    record_id: str
    sha256: str
    filename: str
    size: int | None = None


class RunNotAllowedResponse(BaseModel):
    """A change a run's workflow may not make (`may_change`), not saved."""

    record_id: str | None = None
    name: str | None = None
    kind: str | None = None
    collection: str | None = None
    op: str = Field(description="add, update, delete, add_files or remove_files.")
    field: str | None = None
    reason: str
    step: str | None = None


class SaveRowResponse(BaseModel):
    """One row of a run's save stage: changes of one kind of record, one field
    (or adding/deleting records), by what became of them."""

    kind: str | None = None
    collection: str | None = None
    op: str = Field(description="add, update, delete, add_files or remove_files.")
    field: str | None = Field(default=None, description="None for add and delete.")
    saved: int = Field(default=0, description="Saved (a trial: would be saved).")
    not_allowed: int = Field(
        default=0, description="Left out: `permissions.data` does not allow them."
    )
    unchanged: int = Field(default=0, description="Already held that value.")
    reason: str | None = Field(
        default=None, description='Why not allowed, short: "Selection: can\'t edit".'
    )


class SaveStageResponse(BaseModel):
    """A run's save, its own stage after the steps: the steps propose, this
    saves what `permissions.data` allows, all at once."""

    rows: list[SaveRowResponse] = Field(
        default_factory=list,
        description="Per kind and field, those with changes not allowed first "
        "(at most 200).",
    )
    more_rows: int = Field(default=0, description="Rows beyond those in `rows`.")
    saved: int = 0
    not_allowed: int = 0
    unchanged: int = 0

    @classmethod
    def from_saved(cls, save: dict[str, Any] | None) -> SaveStageResponse | None:
        return cls.model_validate(save) if save else None

    @classmethod
    def merged(cls, saves: list[dict[str, Any]]) -> SaveStageResponse | None:
        """Several civex runs' save stages (one run of many records) as one."""
        if not saves:
            return None
        rows: dict[tuple, dict[str, Any]] = {}
        more = 0
        for save in saves:
            more += int(save.get("more_rows") or 0)
            for r in save.get("rows") or []:
                key = (r.get("kind"), r.get("collection"), r.get("op"), r.get("field"))
                row = rows.setdefault(
                    key, {**r, "saved": 0, "not_allowed": 0, "unchanged": 0}
                )
                for n in ("saved", "not_allowed", "unchanged"):
                    row[n] += int(r.get(n) or 0)
                row["reason"] = row.get("reason") or r.get("reason")
        ordered = sorted(
            rows.values(),
            key=lambda r: (not r["not_allowed"], str(r["kind"]), str(r["field"])),
        )
        return cls(
            rows=[SaveRowResponse.model_validate(r) for r in ordered[:200]],
            more_rows=more + max(0, len(ordered) - 200),
            saved=sum(int(s.get("saved") or 0) for s in saves),
            not_allowed=sum(int(s.get("not_allowed") or 0) for s in saves),
            unchanged=sum(int(s.get("unchanged") or 0) for s in saves),
        )


class SavingProgressResponse(BaseModel):
    """How far a run's save has got while it saves."""

    done: int = Field(
        description="Record changes gone through so far (saved or left out)."
    )
    total: int = Field(description="Record changes the save holds.")
    save: SaveStageResponse | None = Field(
        default=None, description="The save stage so far, per kind and field."
    )

    @classmethod
    def of(cls, got: Any) -> SavingProgressResponse | None:
        """From a `SavingProgress`, or a report dict (`SaveProgress.report`)."""
        if got is None:
            return None
        if isinstance(got, dict):
            got = SavingProgress.from_report(got)
            if got is None:
                return None
        return cls(
            done=got.done,
            total=got.total,
            save=SaveStageResponse.from_saved(got.save),
        )


class WorkflowTrialResponse(BaseModel):
    ok: bool = Field(description="False when a step failed; `error` says which.")
    steps: list[dict] = Field(
        default_factory=list,
        description="Each step as a run records it (status, inputs, outputs).",
    )
    changes: list[TrialRecordChange] = Field(
        default_factory=list,
        description="Every record the run would create, change or delete (the "
        "tried record first; at most the first 50).",
    )
    more_changes: int = Field(
        0, description="Records it touched beyond those in `changes`."
    )
    unapplied: bool = Field(
        False,
        description="`changes` are what the steps tried would leave, before a "
        "run saves them (a trial of one step).",
    )
    would_start: dict[str, int] = Field(
        default_factory=dict,
        description="Runs its saves would start, by workflow.",
    )
    not_allowed: list[RunNotAllowedResponse] = Field(
        default_factory=list,
        description="Changes the workflow's `permissions.data` leaves out of a "
        "run (left out of `changes` too).",
    )
    wanted: list[dict[str, Any]] = Field(
        default_factory=list,
        description="`may_change` entries that would allow everything the "
        "trial changed ({collection, kind, fields, can}).",
    )
    save: SaveStageResponse | None = Field(
        default=None,
        description="The save a run would make after the steps, per kind and field.",
    )
    error: dict | None = Field(
        None, description="{kind, message, retryable, step} when a step failed."
    )
    log: str | None = None
    files_not_here: list[TrialFileNotHere] = Field(
        default_factory=list,
        description="Files the steps need that are only on the server this "
        "project follows: the test didn't run (it downloads nothing without "
        "being asked). Download them, then test again.",
    )


# --- Jobs ---


class RunNoteResponse(BaseModel):
    """One thing a workflow step flagged: `civex warn` (level `warn`, the step
    went on) or `civex fail` (level `fail`, the step stopped)."""

    level: Literal["warn", "fail"]
    step: str
    message: str
    record: str | None = Field(
        default=None, description="The record it is about, when the step named one."
    )


class RunWarningResponse(RunNoteResponse):
    """A note with the run it came from, for showing beside a record."""

    job_id: str
    workflow_name: str
    status: str
    finished_at: datetime | None = None


class WorkflowJobResponse(BaseModel):
    id: str
    workflow_name: str
    record_id: str | None
    schema_name: str
    trigger: str
    status: str
    error: str | None
    # Structured {kind, message, retryable, step} for a failed job
    # (CIVEX-143); null for jobs that succeeded or predate it.
    error_details: dict | None
    log: str | None
    # Per-step execution records (CIVEX-117): [{step_id, plugin, status,
    # inputs, outputs, duration_seconds, error}, ...] in execution order;
    # null for jobs still pending/running or that predate this field.
    step_executions: list[dict] | None
    # Records this run created or updated: [{record_id, schema_name,
    # natural_name, action}, ...] in touch order; null for jobs still
    # pending/running or that predate this field.
    affected_records: list[dict] | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    depth: int = Field(
        default=0,
        description=(
            "How many workflow-triggered-by-workflow hops deep this run is: 0 for "
            "a run started by a person or an ordinary edit, 1 for a run started "
            "by another run's save, and so on."
        ),
    )
    trigger_detail: dict | None = Field(
        default=None,
        description=(
            "What caused the run. `changes` lists each field that changed, with a "
            "short `before` and `after` and whether the workflow was `watched` "
            "for it. `caused_by` is {job_id, workflow} when another run's own "
            "save started this one, else null. Null for a run started by hand."
        ),
    )

    outcome: str = Field(
        default="",
        description=(
            "`status`, except a run that completed but left warnings "
            "(`civex warn`) is `completed_with_warnings`."
        ),
    )
    warning_count: int = Field(
        default=0, description="How many warnings (not failures) the run's steps left."
    )
    warnings: list[RunNoteResponse] = Field(
        default_factory=list,
        description=(
            "What the steps flagged with `civex warn` / `civex fail`, in order. "
            "Notes on the run only: they never held back a record change."
        ),
    )

    not_allowed_count: int = Field(
        default=0,
        description="Changes the workflow's `permissions` did not let it save.",
    )

    @classmethod
    def from_dto(cls, dto: WorkflowJobDTO) -> WorkflowJobResponse:
        return cls(
            id=str(dto.id),
            workflow_name=dto.workflow_name,
            record_id=str(dto.record_id) if dto.record_id else None,
            schema_name=dto.schema_name,
            trigger=dto.trigger,
            status=dto.status,
            error=dto.error,
            error_details=dto.error_details,
            log=dto.log,
            step_executions=dto.step_executions,
            affected_records=dto.affected_records,
            created_at=dto.created_at,
            started_at=dto.started_at,
            finished_at=dto.finished_at,
            depth=dto.depth,
            trigger_detail=dto.trigger_detail,
            outcome=dto.outcome,
            warning_count=dto.warning_count,
            warnings=[RunNoteResponse(**w) for w in dto.warnings],
            not_allowed_count=int((dto.saving or {}).get("not_allowed_count") or 0),
        )


def _step_story(step: dict[str, Any]) -> dict[str, Any]:
    """What a step of this machine's run got, gave and left out, for its card."""
    outputs = step.get("outputs") or {}
    story: dict[str, Any] = {
        "depends_on": list(step.get("depends_on") or []),
        "got": [
            StepGotResponse(name=k, count=c)
            for k, c in step_counts.got_of(step.get("inputs")).items()
        ],
        "outputs": clip_value(outputs)[0] if outputs else None,
    }
    if not_saved.is_saving(outputs):
        unit = not_saved.unit_of(outputs)
        story["saved"] = StepSavedResponse(
            created=int(outputs.get("created") or 0),
            updated=int(outputs.get("updated") or 0),
            unchanged=int(outputs.get("unchanged") or 0),
            not_saved=int(outputs.get("skipped") or 0),
            not_for_step=int(outputs.get("not_for_step") or 0),
            unit=unit,
        )
        if outputs.get("skipped"):
            story["problems"] = [
                StepProblemResponse(
                    reason=str(g["reason"]),
                    count=int(g.get("count") or 0),
                    examples=[str(e) for e in g.get("examples") or [] if e],
                )
                for g in not_saved.groups_of(outputs)
            ]
    return story


def run_stories(
    rows: list[tuple[Any, ...]],
    weights: dict[Any, int] | None = None,
) -> dict[str, dict[str, Any]]:
    """What each step got, saved, left out and gave across a host's run's
    records (civex runs' `step_outputs`: step id, status, inputs, outputs and
    optionally the run's id), by step id, for its card. A row may hold only
    its counts (`step_counts.stored`). `weights`: how many records a run of
    many (a batch) stands for, by its id."""
    out: dict[str, dict[str, Any]] = {}
    for step_id, status, inputs, outputs, *job in rows:
        weight = (weights or {}).get(job[0], 1) if job else 1
        one = step_counts.counts_of(status, inputs, outputs)
        st = out.setdefault(
            step_id,
            {"got": {}, "saved": None, "problems": {}, "gave": {}},
        )
        for name, count in one["got"].items():
            have = st["got"].get(name, 0)
            st["got"][name] = None if have is None or count is None else have + count
        saved = one.get("saved")
        if saved is not None:
            if st["saved"] is None:
                st["saved"] = StepSavedResponse(**saved)
            else:
                for k in (
                    "created",
                    "updated",
                    "unchanged",
                    "not_saved",
                    "not_for_step",
                ):
                    setattr(st["saved"], k, getattr(st["saved"], k) + saved[k])
        for p in one.get("problems") or []:
            have = st["problems"].get(p["reason"])
            examples = list(p.get("examples") or [])
            if have is None:
                st["problems"][p["reason"]] = StepProblemResponse(
                    reason=p["reason"], count=p["count"], examples=examples
                )
            else:
                have.count += p["count"]
                have.examples = (
                    have.examples + [e for e in examples if e not in have.examples]
                )[:3]
        if one.get("wrote"):
            # A step that wrote records (saving, or a built-in): what it saved.
            wrote = st.setdefault("wrote", [0, 0, 0])
            for i, n in enumerate(one["wrote"]):
                wrote[i] += n
        for k, n in (one.get("gave") or {}).items():
            g = st["gave"].setdefault(k, [0, 0])
            g[0] += weight
            g[1] += n
    for v in out.values():
        if v["saved"] is None and "wrote" in v:
            created, changed, _ = v["wrote"]
            v["saved"] = StepSavedResponse(
                created=created,
                updated=changed,
                unchanged=0,
                not_saved=0,
                not_for_step=0,
                unit="record",
            )
    return {
        k: {
            "got": [StepGotResponse(name=n, count=c) for n, c in v["got"].items()],
            "saved": v["saved"],
            "problems": list(v["problems"].values()),
            "gave": [
                StepGaveCountResponse(name=n, records=r, items=i)
                for n, (r, i) in v["gave"].items()
            ],
        }
        for k, v in out.items()
    }


class WorkflowRunStepResponse(BaseModel):
    step_id: str
    plugin: str
    status: str
    duration_seconds: float
    log: list[str] = Field(
        default_factory=list, description="What the step printed, a line each."
    )
    setup_log: list[str] = Field(
        default_factory=list,
        description="A host's runs: what the step's setup commands printed, a "
        "line each, apart from `log`.",
    )
    notes: list[str] = Field(
        default_factory=list,
        description="What the host did for the step (cache restored, ...), a host's runs only.",
    )
    environment: dict[str, str] = Field(
        default_factory=dict,
        description="What the step ran in (an image and its digest, or this "
        "machine's OS and tools), when the host says.",
    )
    error: str | None = Field(
        default=None, description="Why it failed (one record's reason, for many)."
    )
    records: dict[str, int] = Field(
        default_factory=dict,
        description="For a run on many records: how many records the step "
        "ended in each status (success, failed, skipped).",
    )
    longest_seconds: float | None = Field(
        default=None, description="The longest it took on one record, for many."
    )
    waited_seconds: float | None = Field(
        default=None,
        description="A host's runs: how long the step waited for a runner "
        "(the longest of its records), not counted in `duration_seconds`.",
    )
    prepared_seconds: float | None = Field(
        default=None,
        description="A host's runs: how long the runner took to get the step "
        "ready (image, sandbox), not counted in `duration_seconds`.",
    )
    depends_on: list[str] = Field(
        default_factory=list, description="The steps it took its inputs from."
    )
    got: list[StepGotResponse] = Field(
        default_factory=list, description="Its inputs, with how many items each."
    )
    outputs: dict[str, Any] | None = Field(
        default=None,
        description="What it gave, long values cut: this machine's runs only.",
    )
    saved: StepSavedResponse | None = Field(
        default=None, description="A saving step's counts."
    )
    problems: list[StepProblemResponse] = Field(
        default_factory=list,
        description="Why a saving step left rows or files out, once per reason.",
    )
    gave: list[StepGaveCountResponse] = Field(
        default_factory=list,
        description="A host's runs: each output the step gave, on how many "
        "records and how many items in all (outputs it never gave are left out).",
    )
    stories_partial: bool = Field(
        default=False,
        description="`got`, `saved`, `problems` and `gave` were read from the "
        "run's first records only.",
    )
    built: StepBuiltResponse | None = Field(
        default=None,
        description="How the step's environment was made, a part at a time, "
        "when the host can say.",
    )
    name: str | None = Field(
        default=None, description="The step's own name, when the workflow gives one."
    )
    started_at: datetime | None = Field(
        default=None,
        description="When the step itself began; null until it has, or when not known.",
    )


class RunChainLinkResponse(BaseModel):
    """A run before or after another in a chain of workflows."""

    workflow: str
    run_id: str | None = Field(
        default=None,
        description="The run; null for a workflow that will start when the run ends.",
    )
    status: str = "pending"

    @classmethod
    def from_host(cls, link: HostChainLink) -> RunChainLinkResponse:
        return cls(workflow=link.workflow, run_id=link.run_id, status=link.status)


class StepGaveCountResponse(BaseModel):
    name: str
    records: int = Field(description="Records it gave this on.")
    items: int = Field(description="Items in all (a list's length, a number's value).")


class SetupCommandResponse(BaseModel):
    command: str
    seconds: float | None = None
    exit_code: int | None = None
    reused: bool = False
    built_at: datetime | None = Field(
        default=None, description="When a reused line was built, if known."
    )


class StepBuiltResponse(BaseModel):
    """How a step's environment was made; each part null when not known."""

    image: str | None = None
    digest: str | None = None
    image_pulled: bool | None = Field(
        default=None, description="Fetched for the step (false: already there)."
    )
    image_seconds: float | None = None
    setup: list[SetupCommandResponse] = Field(default_factory=list)
    setup_seconds: float | None = None
    setup_reused_from: datetime | None = Field(
        default=None,
        description="An environment prepared earlier was reused: when it was made.",
    )
    packages: list[str] = Field(
        default_factory=list, description='What the setup installed, "name==version".'
    )
    packages_more: int = 0
    cache_restored: bool | None = None
    cache_saved: bool | None = None
    cache_detail: str | None = None
    cpu: float | None = None
    memory_mb: int | None = None
    scratch_mb: int | None = None
    peak_memory_mb: float | None = None
    cpu_seconds: float | None = None
    scratch_used_mb: float | None = Field(
        default=None, description="Scratch space held at the end (null: not measured)."
    )
    scratch_peak_mb: float | None = Field(
        default=None, description="Scratch space held at most (null: not measured)."
    )
    runner: str | None = None
    sandbox: str | None = None
    sandbox_reused: bool | None = None
    sandbox_seconds: float | None = None

    @classmethod
    def from_host(cls, e: HostEnvironment) -> StepBuiltResponse:
        def cut(v: str | None) -> str | None:
            return v[:MAX_FACT_CHARS] if isinstance(v, str) else None

        packages = [str(p)[:MAX_FACT_CHARS] for p in e.packages]
        return cls(
            image=cut(e.image),
            digest=cut(e.digest),
            image_pulled=e.image_pulled,
            image_seconds=e.image_seconds,
            setup=[
                SetupCommandResponse(
                    command=c.command[:MAX_FACT_CHARS],
                    seconds=c.seconds,
                    exit_code=c.exit_code,
                    reused=c.reused,
                    built_at=c.built_at,
                )
                for c in e.setup[:MAX_SETUP_COMMANDS]
            ],
            setup_seconds=e.setup_seconds,
            setup_reused_from=e.setup_reused_from,
            packages=packages[:MAX_PACKAGES],
            packages_more=e.packages_more + max(0, len(packages) - MAX_PACKAGES),
            cache_restored=e.cache_restored,
            cache_saved=e.cache_saved,
            cache_detail=cut(e.cache_detail),
            cpu=e.cpu,
            memory_mb=e.memory_mb,
            scratch_mb=e.scratch_mb,
            peak_memory_mb=e.peak_memory_mb,
            cpu_seconds=e.cpu_seconds,
            scratch_used_mb=e.scratch_used_mb,
            scratch_peak_mb=e.scratch_peak_mb,
            runner=cut(e.runner),
            sandbox=cut(e.sandbox),
            sandbox_reused=e.sandbox_reused,
            sandbox_seconds=e.sandbox_seconds,
        )


class StepGotResponse(BaseModel):
    name: str = Field(description="The input's name.")
    count: int | None = Field(
        default=None, description="How many items or rows it was (a list or table)."
    )


class StepSavedResponse(BaseModel):
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    not_saved: int = Field(default=0, description="Rows or files left out.")
    not_for_step: int = Field(
        default=0, description="Files passed over: not of a type the step takes."
    )
    unit: str = Field(default="row", description="row or file.")


class StepProblemResponse(BaseModel):
    reason: str
    count: int
    examples: list[str] = Field(default_factory=list)


class ArtifactResponse(BaseModel):
    """A set of files a run kept (`civex artifact upload`): downloaded as a zip."""

    name: str
    size: int = Field(description="Bytes in all its files.")
    files: int | None = Field(default=None, description="How many files, when known.")
    url: str | None = Field(
        default=None,
        description="Where to download it, when the host serves it elsewhere than "
        "`GET /jobs/{id}/artifacts/{name}`.",
    )

    @classmethod
    def from_host(cls, a: HostArtifact) -> ArtifactResponse:
        return cls(name=a.name, size=a.size, url=a.url)


class RerunRunRequest(BaseModel):
    only_failed: bool = Field(
        default=False, description="Run again only on the records it did not get done."
    )
    fresh: bool = Field(
        default=False,
        description="Without anything the host kept from earlier runs (a cache, "
        "a warm machine).",
    )


class RunFailedRecordResponse(BaseModel):
    record_id: str
    error: str


class RunApprovalResponse(BaseModel):
    caused_by: list[str] = Field(default_factory=list)
    secrets: list[str] = Field(default_factory=list)
    network: str | None = None
    until: datetime | None = None


class WorkflowRunResponse(BaseModel):
    """One run of a workflow, as a host reads it (`GET /runs`): the stable,
    small form of a job. `log` and `steps` are only in the single-run read."""

    id: str
    workflow: str
    status: str = Field(
        description="pending, running, completed, failed, cancelled, or for a "
        "workflow with `review: true` review (waiting), rejected or expired; on "
        "a host also approval (waiting for approval to run) and not_started "
        "(a trigger it did not act on, `error` says why)."
    )
    trigger: str
    record_id: str | None
    batch_size: int = Field(
        description="Records the run was started for (more than 1 for a batch run)."
    )
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    duration_seconds: float | None = Field(
        description="Null until the run has finished."
    )
    records_touched: int | None = Field(
        description="Records it created, updated or deleted. Null until finished."
    )
    steps_run: int = 0
    error: str | None = None
    steps: list[WorkflowRunStepResponse] | None = None
    log: str | None = None
    url: str | None = Field(
        default=None,
        description="Where the host that made the run shows it; null for a run "
        "made here.",
    )
    failed_at: dict[str, Any] | None = Field(
        default=None,
        description="For a failed run: `step_id` of the first step that failed and "
        "the `file` and `line` its error names (the last place), each null when "
        "not known. The run page links to it.",
    )
    step: str | None = Field(
        default=None, description="The step a running run is on, when known."
    )
    done: int | None = Field(
        default=None, description="Records done so far, when the host knows."
    )
    total: int | None = Field(
        default=None, description="Records to do in all, when the host knows."
    )
    steps_done: int | None = None
    steps_total: int | None = None
    artifacts: list[ArtifactResponse] | None = Field(
        default=None, description="What the run kept, when the host shows it."
    )
    counts: dict[str, int] = Field(
        default_factory=dict,
        description="What a host's run came to (`records`, `changed`), when it says.",
    )
    can_cancel: bool = Field(
        default=False, description="Whether `POST /runs/{id}/cancel` may be asked."
    )
    can_rerun: bool = Field(
        default=False, description="Whether `POST /runs/{id}/rerun` may be asked."
    )
    rerun_options: list[str] = Field(
        default_factory=list,
        description="What a rerun may ask for: `only_failed`, `fresh`.",
    )
    failed_records: list[RunFailedRecordResponse] | None = Field(
        default=None,
        description="The records a host's run did not get done, and why, when "
        "the host tracks them (at most 100).",
    )
    outcome: str = Field(
        default="",
        description="`status`, except a completed run that left warnings is "
        "`completed_with_warnings`.",
    )
    stage: str | None = Field(
        default=None,
        description="Where a run that has not ended stands: queued, "
        "waiting_for_runner, preparing (a runner is setting up) or running. "
        "Null when the host cannot say.",
    )
    mine: bool | None = Field(
        default=None,
        description="Whether the caller started this run; null when not known.",
    )
    failed: int | None = Field(
        default=None, description="Records it did not get done so far, when counted."
    )
    chunks_done: int | None = None
    chunks_total: int | None = None
    warning_count: int = Field(
        default=0, description="How many warnings the run's steps left (`civex warn`)."
    )
    warnings: list[RunNoteResponse] | None = Field(
        default=None,
        description="The warnings a run left, in order, when known (at most "
        "100; `warning_count` is the total).",
    )
    started_by: str | None = Field(
        default=None, description="Who started it, when the host says."
    )
    minutes: float | None = Field(
        default=None,
        description="Minutes its steps ran on the host's runners, when it says.",
    )
    runner_class: str | None = Field(
        default=None, description="The kind of runner it ran on, when the host says."
    )
    workflow_version: int | None = Field(
        default=None,
        description="The version of the workflow it ran (its History), when known.",
    )
    can_undo: bool = Field(
        default=False,
        description="Whether `POST /runs/{id}/undo` may be asked (each change is "
        "still checked against the caller's rights).",
    )
    may_see_details: bool = Field(
        default=True,
        description="Whether `/runs/{id}/changes` and `/runs/{id}/steps/{step}` "
        "answer for the caller.",
    )
    rerun_of: str | None = Field(
        default=None, description="The run this one was started again from."
    )
    flow_hours: float | None = Field(
        default=None,
        description="The host keeps what each step took in and gave per record "
        "for this many hours after a run ends; null: kept with the run.",
    )
    flow_kept: bool = Field(
        default=True,
        description="Whether `/runs/{id}/steps/{step}` still has it.",
    )
    not_allowed_count: int = Field(
        default=0,
        description="Changes the workflow's `permissions.data` did not let it save.",
    )
    held_count: int | None = Field(
        default=None,
        description="A run waiting for review (status `review`): changes it holds.",
    )
    held_until: datetime | None = Field(
        default=None, description="When what it holds lapses (status `expired`)."
    )
    can_review: bool = Field(
        default=False,
        description="Whether `POST /runs/{id}/approve` and `/reject` may be asked.",
    )
    approval: RunApprovalResponse | None = Field(
        default=None,
        description="A run waiting for approval to run (status `approval`): who "
        "caused it and what it would get.",
    )
    saving_seconds: float | None = Field(
        default=None, description="How long saving its changes took, when known."
    )
    saving_progress: SavingProgressResponse | None = Field(
        default=None,
        description="While it saves its changes: how far the save has got.",
    )
    preparing_done: int | None = Field(
        default=None,
        description="While it is being prepared: records read in so far.",
    )
    preparing_total: int | None = Field(
        default=None, description="Records to read in before its first step."
    )
    has_setup: bool = Field(
        default=False,
        description="Whether it sets up an environment before its steps (a "
        "step runs a program).",
    )
    save: SaveStageResponse | None = Field(
        default=None,
        description="Its save stage, per kind and field (a run on this device; a "
        "host's runs: `/runs/{id}/changes`).",
    )
    stage_since: datetime | None = Field(
        default=None,
        description="Since when a run that has not ended has been at its `stage`.",
    )
    after: RunChainLinkResponse | None = Field(
        default=None,
        description="The run whose end started this one (`workflow_finished`).",
    )
    then: list[RunChainLinkResponse] = Field(
        default_factory=list,
        description="The runs this one's end started, or the workflows that "
        "will start when it ends (`run_id` null).",
    )

    @classmethod
    def from_host(
        cls,
        run: HostRun,
        log: list[str] | None = None,
        artifacts: list[HostArtifact] | None = None,
        detail: HostRunDetail | None = None,
    ) -> WorkflowRunResponse:
        now = datetime.now(UTC)
        created = run.created_at or run.started_at or now
        duration = (
            (run.finished_at - run.started_at).total_seconds()
            if run.finished_at and run.started_at
            else None
        )
        return cls(
            id=run.id,
            workflow=run.workflow,
            status=run.status,
            trigger=run.trigger,
            record_id=None,
            batch_size=run.record_count,
            created_at=created,
            started_at=run.started_at,
            finished_at=run.finished_at,
            duration_seconds=duration,
            records_touched=run.counts.get("changed"),
            error=run.error,
            steps=[
                WorkflowRunStepResponse(
                    step_id=x.id,
                    plugin="",
                    status=x.status,
                    duration_seconds=x.duration_seconds or 0.0,
                    waited_seconds=x.waited_seconds,
                    prepared_seconds=x.prepared_seconds,
                    log=collapse(x.log)[-MAX_STEP_LOG_LINES:],
                    setup_log=[str(v) for v in x.setup_log[-MAX_SETUP_LOG_LINES:]],
                    # What the runner did on the way (a reused sandbox, a
                    # restored cache), shown with the setup.
                    notes=x.notes[-MAX_STEP_LOG_LINES:],
                    environment=bounded_environment(x.environment),
                    built=StepBuiltResponse.from_host(x.built)
                    if x.built is not None
                    else None,
                    name=x.name,
                    started_at=x.started_at,
                )
                for x in detail.steps
            ]
            if detail is not None and detail.steps is not None
            else None,
            steps_run=sum(
                1
                for x in (detail.steps or [] if detail is not None else [])
                if x.status in ("completed", "failed", "running")
            ),
            log="\n".join(
                in_step_order(
                    log,
                    [x.id for x in (detail.steps or [] if detail is not None else [])],
                )
            )
            if log is not None
            else None,
            url=run.url,
            counts=dict(run.counts),
            stage=run.stage if run.stage in STAGES else None,
            preparing_done=run.preparing_done,
            preparing_total=run.preparing_total,
            mine=run.mine,
            failed=run.failed,
            chunks_done=run.chunks_done,
            chunks_total=run.chunks_total,
            can_cancel=detail.can_cancel if detail is not None else False,
            can_rerun=detail.can_rerun if detail is not None else False,
            rerun_options=list(detail.rerun_options) if detail is not None else [],
            failed_records=[
                RunFailedRecordResponse(record_id=f.record_id, error=f.error)
                for f in detail.failed_records
            ]
            if detail is not None and detail.failed_records is not None
            else None,
            outcome="completed_with_warnings"
            if run.status == "completed" and run.warning_count > 0
            else run.status,
            warning_count=run.warning_count,
            warnings=[
                RunNoteResponse(
                    level="warn", step=w.step, message=w.message, record=w.record_id
                )
                for w in detail.warnings[:MAX_WARNINGS]
            ]
            if detail is not None and detail.warnings is not None
            else None,
            step=run.step,
            done=run.done,
            total=run.total,
            steps_done=run.steps_done,
            steps_total=run.steps_total,
            artifacts=[ArtifactResponse.from_host(a) for a in artifacts]
            if artifacts is not None
            else None,
            started_by=run.started_by,
            minutes=run.minutes or None,
            runner_class=run.runner_class,
            workflow_version=run.version,
            can_undo=detail.can_undo if detail is not None else False,
            may_see_details=detail.may_see_details if detail is not None else False,
            rerun_of=run.rerun_of,
            flow_hours=detail.flow_hours if detail is not None else None,
            flow_kept=detail.flow_kept
            if detail is not None and detail.flow_hours is not None
            else True,
            not_allowed_count=run.not_allowed_count,
            held_count=run.held_count,
            held_until=run.held_until,
            can_review=detail.can_review if detail is not None else False,
            approval=RunApprovalResponse(
                caused_by=list(run.approval.caused_by),
                secrets=list(run.approval.secrets),
                network=run.approval.network,
                until=run.approval.until,
            )
            if run.approval is not None
            else None,
            saving_seconds=run.saving_seconds,
            saving_progress=SavingProgressResponse.of(run.saving_progress)
            if run.status in ("pending", "running")
            else None,
            has_setup=run.has_setup,
            stage_since=run.stage_since if run.stage in STAGES else None,
            after=RunChainLinkResponse.from_host(detail.after)
            if detail is not None and detail.after is not None
            else None,
            then=[RunChainLinkResponse.from_host(x) for x in detail.then]
            if detail is not None
            else [],
        )

    @classmethod
    def from_dto(cls, dto: WorkflowJobDTO, detail: bool = False) -> WorkflowRunResponse:
        steps = dto.step_executions or []
        return cls(
            id=str(dto.id),
            workflow=dto.workflow_name,
            status=dto.status,
            trigger=dto.trigger,
            record_id=str(dto.record_id) if dto.record_id else None,
            batch_size=dto.batch_size,
            created_at=dto.created_at,
            started_at=dto.started_at,
            finished_at=dto.finished_at,
            duration_seconds=dto.duration_seconds,
            records_touched=dto.records_touched,
            steps_run=sum(1 for x in steps if x.get("status") != "skipped"),
            error=dto.error,
            steps=[
                WorkflowRunStepResponse(
                    step_id=x["step_id"],
                    plugin=x["plugin"],
                    status=x["status"],
                    duration_seconds=x.get("duration_seconds") or 0.0,
                    error=x.get("error"),
                    **_step_story(x),
                )
                for x in steps
            ]
            if detail
            else None,
            warnings=[
                RunNoteResponse(
                    level="fail" if w.get("level") == "fail" else "warn",
                    step=str(w.get("step") or ""),
                    message=str(w.get("message") or ""),
                    record=str(w["record"]) if w.get("record") else None,
                )
                for w in dto.warnings[:MAX_WARNINGS]
            ]
            if detail
            else None,
            warning_count=dto.warning_count,
            outcome=dto.outcome,
            can_undo=dto.status == "completed" and bool(dto.records_touched),
            log=dto.log if detail else None,
            failed_at=failed_at(dto.error, dto.log, steps)
            if detail and dto.status == "failed"
            else None,
            **_saving_fields(dto.saving, dto.status),
        )


def _saving_fields(saving: dict[str, Any] | None, status: str) -> dict[str, Any]:
    """What a civex run's `saving` adds to its `WorkflowRunResponse`."""
    saving = saving or {}
    held = status == "review"
    until = saving.get("held_until") if held else None
    return {
        "not_allowed_count": int(saving.get("not_allowed_count") or 0),
        "held_count": int(saving.get("held_count") or 0) if held else None,
        "held_until": datetime.fromisoformat(until) if until else None,
        "can_review": held,
        "saving_seconds": saving.get("seconds"),
        "save": SaveStageResponse.from_saved(saving.get("save")),
    }


class RunKindChangesResponse(BaseModel):
    kind: str | None = Field(description="The kind of record; None: gone for good.")
    added: int = 0
    changed: int = 0
    deleted: int = 0
    restored: int = 0


class RunFieldChangesResponse(BaseModel):
    kind: str | None = None
    field: str
    label: str
    count: int = Field(description="How many of the records read it set.")


class RunRecordChangeResponse(BaseModel):
    record_id: str
    action: str = Field(description="added, changed, deleted or restored.")
    name: str | None = None
    kind: str | None = None
    status: str | None = Field(
        default=None, description="Where the record is now (deleted: in the bin)."
    )
    fields: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Its fields the run set, before and after (at most 8).",
    )
    more_fields: int = 0


class RunHeldChangeResponse(BaseModel):
    """A change a run waiting for review holds."""

    action: str = Field(description="added, changed or deleted.")
    record_id: str | None = Field(
        default=None, description="None for a record it would add."
    )
    name: str | None = None
    kind: str | None = None
    collection: str | None = None
    fields: list[dict[str, Any]] = Field(
        default_factory=list,
        description="{name, before, after} of the fields it would set (at most 8).",
    )
    more_fields: int = 0


class RunChangesResponse(BaseModel):
    """What a run wrote: whole counts per kind, the fields it set, and the
    first records it changed."""

    kinds: list[RunKindChangesResponse]
    fields: list[RunFieldChangesResponse]
    fields_partial: bool = Field(
        description="The field counts are over the first changes only."
    )
    records: list[RunRecordChangeResponse]
    more_records: int
    total: int = Field(description="Record changes in all.")
    not_allowed: list[RunNotAllowedResponse] = Field(
        default_factory=list,
        description="Changes the workflow's `permissions.data` did not let it save "
        "(the first 200 of each civex run).",
    )
    not_allowed_count: int = Field(default=0, description="Not allowed, in all.")
    held: list[RunHeldChangeResponse] = Field(
        default_factory=list,
        description="A run waiting for review: the changes it holds (the first 50).",
    )
    held_count: int = Field(default=0, description="Changes held, in all.")
    save: SaveStageResponse | None = Field(
        default=None,
        description="The run's save stage, per kind and field (runs since it was "
        "kept).",
    )


class RunStepDetailResponse(BaseModel):
    """One step of a run on one record: what it took in and what it gave,
    long values cut (`clipped`)."""

    job_id: str
    record_id: str | None = None
    step_id: str
    plugin: str
    status: str
    duration_seconds: float = 0.0
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] | None = None
    error: str | None = None
    clipped: bool = False
    names_only: bool = Field(
        default=False,
        description="Too big to keep: only the names of what it took in and gave.",
    )


class RunRecordChangeBrief(BaseModel):
    record_id: str
    action: str = Field(description="added, changed, deleted or restored.")
    name: str | None = None
    kind: str | None = None
    fields: list[dict[str, Any]] = Field(
        default_factory=list, description="Its first fields, before and after."
    )
    field_names: list[str] = Field(
        default_factory=list, description="The fields it set, by label (at most 100)."
    )
    field_count: int = 0


class RunRecordRowResponse(BaseModel):
    """One record of a host's run: how it went and what it changed."""

    job_id: str
    record_id: str | None = None
    name: str | None = Field(default=None, description="The record's name now.")
    kind: str | None = None
    status: str
    seconds: float | None = Field(
        default=None,
        description="How long its run took (none in a batch: only the batch's is known).",
    )
    batch: int | None = Field(
        default=None,
        description="Run together with others: how many records its run held.",
    )
    error: str | None = None
    summary: str | None = Field(
        default=None,
        description="What its run said: the last line it printed (in a batch, "
        "the last note on this record).",
    )
    changes: list[RunRecordChangeBrief] = Field(default_factory=list)
    more_changes: int = 0


class RunRecordsResponse(BaseModel):
    rows: list[RunRecordRowResponse] = Field(default_factory=list)
    total: int = Field(description="Records matching the filter.")
    statuses: dict[str, int] = Field(
        default_factory=dict, description="Records per status, the whole run."
    )
    changed: int = Field(
        default=0, description="Records the run changed or that failed, the whole run."
    )
    offset: int = 0
    limit: int = 50


class RerunJobsRequest(BaseModel):
    ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Ids of the runs to repeat. Each is queued as a new run.",
    )
    filter: dict[str, Any] | None = Field(
        default=None,
        description="Instead of ids: repeat every run this filter matches (the "
        "same filter tree as GET /jobs, at most 1000 runs).",
    )
    search: str | None = Field(
        default=None,
        description="Instead of ids, or with filter: only the runs this search "
        "matches, as GET /jobs?search= lists them.",
    )


class SkippedJob(BaseModel):
    id: str
    reason: str = Field(description="Why this run could not be repeated.")


class DeleteJobsRequest(BaseModel):
    ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=1000,
        description="Ids of the runs to delete.",
    )
    filter: dict[str, Any] | None = Field(
        default=None,
        description="Instead of ids: delete every run this filter matches (the "
        "same filter tree as GET /jobs), however many.",
    )
    search: str | None = Field(
        default=None,
        description="Instead of ids, or with filter: only the runs this search "
        "matches, as GET /jobs?search= lists them.",
    )
    every: bool = Field(
        default=False,
        description="With no ids, filter or search: delete every run.",
    )


class DeleteJobsResponse(BaseModel):
    deleted: int = Field(description="How many runs were deleted.")


class RerunJobsResponse(BaseModel):
    started: list[WorkflowJobResponse] = Field(
        description="The new runs that were queued, in the order asked."
    )
    skipped: list[SkippedJob] = Field(
        description="Runs that could not be repeated, such as one whose record "
        "has since been deleted."
    )


class RunManyRequest(RecordQueryRequest):
    """Which records to run on: exactly `record_ids`, or every record the query
    (`schema_name`, `collection`, `within`, `filter`, `where`, `search`) lists:
    "all N matching" is what a list with those filters shows."""

    record_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=2000,
        description="Exactly these records (the query fields are then ignored). "
        "To go past 2000, send the query instead.",
    )
    values: dict[str, Any] = Field(
        default_factory=dict,
        max_length=20,
        description="The `value` inputs it is started with, by input name (a "
        "number, yes/no or text); one left out, or blank, takes its `default`.",
    )


class HostedRunResponse(BaseModel):
    """A run the host started in place of running it here (202)."""

    id: str
    workflow: str
    status: str = Field(description="pending, running, completed, failed or cancelled.")
    url: str | None = Field(
        default=None, description="Where to see the run, when the host has a page."
    )
    record_count: int = 0


class RunManyResponse(BaseModel):
    started: list[WorkflowJobResponse] = Field(
        default_factory=list,
        description="The runs that were queued, in the order asked.",
    )
    hosted: HostedRunResponse | None = Field(
        default=None,
        description="Set instead of `started` when the host makes the runs "
        "itself: the first run it was handed (one run for up to 10,000 records).",
    )
    skipped: list[SkippedJob] = Field(
        default_factory=list,
        description="Records the workflow was not run on, each with why: not "
        "found, or not the schema the workflow is for.",
    )
    runs: int = Field(
        default=0,
        description="How many runs were queued (or handed to the host) in all; "
        "`started` lists at most the first 500.",
    )
    records: int = Field(
        default=0, description="How many records those runs are for, in all."
    )


class RunStepResponse(BaseModel):
    job_id: str = Field(description="The run.")
    workflow: str = Field(description="The workflow it is a run of.")
    step: str = Field(description="The step it is on.")
    plugin: str = Field(description="The plugin that step runs.")
    done: float | None = Field(
        default=None,
        description="How much of the step is done, as the plugin counts it; null "
        "until the plugin says.",
    )
    total: float | None = Field(
        default=None, description="How much there is in all; null if not known."
    )
    message: str = Field(
        default="", description="What the step is doing now, in the plugin's words."
    )


class BatchResponse(BaseModel):
    total: int = Field(
        description="Every run in the current stretch of work: those finished "
        "since the queue was last empty, plus those still waiting or running."
    )
    active: int = Field(description="Of those, waiting or running.")
    completed: int = Field(description="Of those, finished successfully.")
    failed: int = Field(description="Of those, failed.")
    cancelled: int = Field(description="Of those, cancelled.")
    started_at: datetime = Field(
        description="When the earliest run in this stretch was queued."
    )


class RunFieldResponse(BaseModel):
    name: str
    label: str
    type: str = Field(description="string, enum, integer or datetime.")
    description: str
    choices: list[str] | None = Field(
        default=None, description="Fixed choices, when there are any."
    )
    operators: list[str] = Field(description="Operators a condition on it accepts.")


class FailureGroupResponse(BaseModel):
    workflow: str
    kind: str | None = Field(description="The failure type, such as timeout.")
    step: str | None = Field(description="The step that failed.")
    message: str | None = Field(description="The failure's own message.")
    count: int = Field(description="How many runs failed this way.")
    last_at: datetime = Field(description="When one last did.")


class AutomationStatusResponse(BaseModel):
    paused: bool = Field(
        description=(
            "True while automation is paused: triggers start nothing, waiting "
            "runs are not picked up, and manual runs are refused."
        )
    )
    pending: int = Field(description="Runs waiting to start.")
    running: int = Field(description="Runs in progress.")
    cancelled: int = Field(
        default=0,
        description="How many runs the call just cancelled (stop only).",
    )
    batch: BatchResponse | None = Field(
        default=None,
        description="The current stretch of work with how many have succeeded and "
        "failed so far; null when nothing is waiting or running.",
    )
    steps: list[RunStepResponse] = Field(
        default_factory=list,
        description="For each run going on in this server, the step it is on and "
        "how far that step has got.",
    )


# --- Audit ---


class AuditChange(BaseModel):
    field: str = Field(
        description="The field (record entries) or attribute (everything else) "
        "that changed, by name."
    )
    label: str | None = Field(
        default=None,
        description="The field's display name now; null when it has since been "
        "renamed or deleted, or for a non-record entry.",
    )
    dtype: str | None = Field(
        default=None, description="The field's type, when it still exists."
    )
    before: Any = Field(default=None, description="The value before; null if unset.")
    after: Any = Field(default=None, description="The value after; null if unset.")
    deleted: dict[str, Any] | None = Field(
        default=None,
        description="Set when this field has since been deleted: status "
        "(deleted = can still be restored, gone = permanently deleted), its id "
        "and, for a deleted one, the schema to restore it on and when it was "
        "deleted.",
    )


class AuditNow(BaseModel):
    kind: str = Field(
        description="What the entry is about: record, collection, schema or field."
    )
    status: str = Field(
        description="live (it exists), deleted (in Recently Deleted, restorable) "
        "or gone (permanently deleted)."
    )
    ref: str | None = Field(
        default=None,
        description="What to restore or purge it by: a record's or field's id, "
        "else its name.",
    )
    name: str | None = Field(default=None, description="Its name now.")
    schema_name: str | None = Field(
        default=None,
        description="Its schema (for a field, the schema it belongs to); known "
        "even for a record that is gone for good.",
    )
    collection: str | None = Field(default=None, description="The collection it is in.")
    deleted_at: datetime | None = None


class AuditLogResponse(BaseModel):
    id: str
    action: str = Field(description="One of: create, update, delete, restore, purge.")
    actor: str | None = Field(
        default=None,
        description="Who made the change, as reported by the machine that made "
        "it (the name chosen in the project, else the operating-system user). "
        "Not verified. Null for entries from before this was recorded.",
    )
    device: str | None = Field(
        default=None,
        description="For a synced change, the device it came through, as the "
        "authority stamped it from that device's token (verified). Null for a "
        "change made on the authority, not synced yet, or synced before this "
        "was kept.",
    )
    entity_type: str = Field(
        description="One of: record, schema, field, dataset, view."
    )
    entity_id: str
    old_data: dict[str, Any] | None = Field(
        default=None,
        description="The thing before the change. A delete has it whole; an edit "
        "or restore, which is stored as only what changed, has the thing's "
        "identity (id, name, label, where it sits) and the values it changed, so "
        "anything absent was not changed. A record's values are keyed by field "
        "id, so an entry survives a rename; `changes` has them by current name. "
        "Null on create.",
    )
    new_data: dict[str, Any] | None = Field(
        default=None,
        description="The thing after the change: whole for a create, identity "
        "and the changed values for an edit or restore (see `old_data`). Null on "
        "delete.",
    )
    changes: list[AuditChange] = Field(
        default_factory=list,
        description="What the entry changed, field by field, in schema order. "
        "A delete or purge lists the values that were lost; a restore lists "
        "nothing.",
    )
    now: AuditNow | None = Field(
        default=None,
        description="Where the record this entry is about is now, so a lost one "
        "can be told from one that was edited, deleted or purged.",
    )
    sync: list[dict[str, Any]] = Field(
        default_factory=list,
        description="What became of this change when it was sent to the authority, "
        "if it did not go in as made: one row per clash, refusal or edit against a "
        "delete (kind, field_label, yours, theirs, base, theirs_actor, status, "
        "resolution, message, attempted, changes; the same rows as "
        "`/remote/conflicts`), open or settled. Empty for a change that went in as "
        "made, and when the project follows no authority.",
    )
    thinned: bool = Field(
        default=False,
        description="Older than the project keeps the values of changes for "
        "(retention's `values_days`): who, what and when are left, and the "
        "thing's identity in `new_data`; `changes` is empty and it can't be "
        "undone.",
    )
    timestamp: datetime

    @classmethod
    def from_dto(cls, dto: AuditLogDTO) -> AuditLogResponse:
        sides = entry_snapshots(dto.old_data, dto.new_data, dto.delta)
        return cls(
            id=str(dto.id),
            action=dto.action,
            actor=dto.actor,
            device=dto.device,
            entity_type=dto.entity_type,
            entity_id=str(dto.entity_id),
            # Both sides however the entry was stored, so a reader comparing
            # old with new sees only what changed.
            old_data=sides[0],
            new_data=sides[1],
            changes=[AuditChange(**c) for c in dto.changes],
            now=AuditNow(**dto.now) if dto.now else None,
            sync=dto.sync,
            thinned=dto.format == THINNED,
            timestamp=dto.timestamp,
        )


class AuditBatchResponse(BaseModel):
    id: str
    kind: str = Field(description="import, delete, restore, purge or workflow.")
    label: str | None = Field(
        default=None, description="A workflow's name or an import's file."
    )
    ref: str | None = Field(
        default=None, description="What started it, e.g. a workflow run's id."
    )
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: AuditBatchDTO) -> AuditBatchResponse:
        return cls(**dto.to_dict())


class AuditPart(BaseModel):
    entity_type: str
    action: str
    count: int


class AuditAlreadyDone(BaseModel):
    count: int
    by: list[str] = Field(default_factory=list)
    own: int = Field(
        default=0, description="How many were made by this person's other devices."
    )
    own_devices: list[str] = Field(default_factory=list)


class AuditEventResponse(BaseModel):
    id: str = Field(description="The entry's id, or the batch's.")
    kind: str = Field(description="entry (a single change) or batch.")
    timestamp: datetime = Field(description="The latest change in it.")
    count: int = Field(description="Changes in it that match the filters.")
    entry: AuditLogResponse | None = Field(
        default=None, description="The change itself, for kind=entry."
    )
    batch: AuditBatchResponse | None = Field(
        default=None, description="What the batch was, for kind=batch."
    )
    parts: list[AuditPart] = Field(
        default_factory=list,
        description="For a batch, what it holds by kind of thing and action. Its "
        "entries are listed at /audit/batches/{id}/entries.",
    )
    actor: str | None = Field(
        default=None,
        description="Who made it, as reported by the machine that made it; for "
        "a batch, who made its changes. Null when it was not recorded.",
    )
    device: str | None = Field(
        default=None,
        description="For a synced change, the device it came through (verified "
        "by the authority).",
    )
    already_done: AuditAlreadyDone | None = Field(
        default=None,
        description="For a synced batch, how many of its deletes the authority "
        "found already made by another change, and who made those. They are "
        "not counted in `count` and `parts`.",
    )

    @classmethod
    def from_dto(cls, dto: AuditEventDTO) -> AuditEventResponse:
        return cls(
            id=str(dto.id),
            kind="batch" if dto.batch else "entry",
            timestamp=dto.timestamp,
            count=dto.count,
            entry=AuditLogResponse.from_dto(dto.entry) if dto.entry else None,
            batch=AuditBatchResponse.from_dto(dto.batch) if dto.batch else None,
            parts=[AuditPart(**p) for p in dto.parts],
            actor=dto.actor,
            device=dto.device,
            already_done=AuditAlreadyDone(**dto.already_done)
            if dto.already_done
            else None,
        )


class PaginatedAuditEventsResponse(BaseModel):
    items: list[AuditEventResponse]
    total: int
    offset: int
    limit: int


class EarlierAuditResponse(BaseModel):
    items: list[AuditEventResponse] = Field(
        description="Events from before this project was copied, read from the "
        "server just now and not kept here; newest first."
    )
    next_before: int | None = Field(
        description="Pass as `before` for the page before this one; null when "
        "there is nothing earlier. A page can be empty with this set (a long "
        "run the device may not read): ask again."
    )
    offline: bool = Field(
        default=False,
        description="The server could not be reached, so nothing was read; "
        "`next_before` is the same as asked.",
    )


class OpenBatchRequest(BaseModel):
    kind: Literal["import"] = Field(
        default="import",
        description="What the batch is. Only an import is opened by a client; the "
        "server opens its own for deletes, restores and workflow runs.",
    )
    label: str | None = Field(default=None, description="E.g. the file imported.")


class RevertRequest(BaseModel):
    fields: list[str] | None = Field(
        default=None,
        description="Only put these fields back. Omit to revert everything the "
        "entry changed.",
    )
    force: bool = Field(
        default=False,
        description="Also overwrite fields that were edited since the entry.",
    )


class RevertFieldResponse(BaseModel):
    field: str
    label: str | None = None
    dtype: str | None = None
    current: Any = Field(default=None, description="What the record holds now.")
    target: Any = Field(default=None, description="What reverting would put back.")
    status: str = Field(
        description="apply (still as the entry left it), conflict (edited since; "
        "reverted only when forced), same (already the older value) or skipped "
        "(cannot be put back; see reason)."
    )
    reason: str | None = None


class RestoreAllRequest(BaseModel):
    plan_key: str | None = Field(
        default=None,
        description="The `key` of the plan made for this same filter: what it "
        "found is reused if history has not moved since, else it is found again.",
    )
    filter: dict[str, Any] | None = Field(
        default=None,
        description="The history filter tree whose matches are restored (the one "
        "`GET /audit/events` takes), or null for everything deleted.",
    )
    q: str | None = Field(default=None, description="Text the changes must contain.")
    batch: str | None = Field(
        default=None,
        description="Only what this batch deleted: the id of a bulk delete (a "
        "record and everything beneath it) from `/audit/events`.",
    )


class RestoreAllPlanResponse(BaseModel):
    collections: int = Field(description="Deleted collections matched.")
    schemas: int = Field(description="Deleted schemas matched.")
    fields: int = Field(default=0, description="Deleted fields matched.")
    records: int = Field(description="Deleted records matched.")
    things: int = Field(description="All of the above.")
    restores: int = Field(
        description="Records that would be live afterwards, counting what came "
        "back with each, once."
    )
    blocked: int = Field(
        description="Matched, but under something deleted that is not in the set "
        "(for a field, also one whose name has since been taken)."
    )
    key: str | None = Field(
        default=None,
        description="Send this as `plan_key` to restore with what was found here "
        "instead of searching again (used only while history has not moved, "
        "and for a short while).",
    )

    @classmethod
    def from_dto(cls, dto: RestoreAllPlanDTO) -> RestoreAllPlanResponse:
        return cls(**dto.to_dict())


class RestoreAllResultResponse(BaseModel):
    restored: int = Field(description="Things brought back.")
    records: int = Field(description="Records that came back in all.")
    blocked: int = Field(
        description="Left deleted: a parent is deleted and not in the set, or a "
        "field's name has been taken."
    )

    @classmethod
    def from_dto(cls, dto: RestoreAllResultDTO) -> RestoreAllResultResponse:
        return cls(**dto.to_dict())


class BlockerResponse(BaseModel):
    kind: str = Field(description="collection, schema or record.")
    id: str
    name: str = Field(description="What to call it: a name, or a record's name.")


class RestoreConflictResponse(BaseModel):
    record_id: str = Field(description="The record that can't come back.")
    record_name: str
    existing_id: str = Field(
        description="The live record that now holds the same unique values."
    )
    existing_name: str
    fields: list[str] = Field(description="The unique key's field names.")
    message: str = Field(description="The whole explanation, in plain words.")


class RestorePlanResponse(BaseModel):
    kind: str = Field(description="record, collection, schema or field.")
    id: str
    name: str
    schema_name: str | None = Field(
        default=None, description="For a field: the schema it belongs to."
    )
    records: int = Field(
        description="How many records come back: those deleted together with "
        "this, the record itself included when it is one. Never something "
        "deleted on its own earlier."
    )
    blocked_by: BlockerResponse | None = Field(
        default=None,
        description="The deleted collection, schema or record that must be "
        "restored first. Null when it can be restored now.",
    )
    collection: str | None = Field(
        default=None, description="For a record: the collection it will be in."
    )
    collection_id: str | None = None
    deleted_at: datetime | None = Field(
        default=None, description="When it was deleted."
    )
    parents_needed: int | None = Field(
        default=None,
        description="For a record held back only by deleted records above it: "
        "how many of them. `POST .../restore?with_parents=true` brings each "
        "back by itself (not what was deleted alongside it), so just this record "
        "(`&only_this=true`) comes back as `parents_needed + 1` records and "
        "its deleted siblings stay deleted. Null otherwise.",
    )
    blocked: str | None = Field(
        default=None,
        description="Why it can't be restored yet, in plain words. Null when it can.",
    )
    conflict: RestoreConflictResponse | None = Field(
        default=None,
        description="Set when another record has taken the values of a "
        "uniqueness key while this one was deleted: restoring is refused until "
        "that record is changed or deleted.",
    )
    can_restore: bool

    @classmethod
    def from_dto(cls, dto: RestorePlanDTO) -> RestorePlanResponse:
        return cls(**dto.to_dict())


class RevertPlanResponse(BaseModel):
    audit_id: str
    entity_type: str
    entity_id: str
    kind: str | None = Field(
        default=None,
        description="update (put fields back), restore (undo a delete) or "
        "delete (undo a create). Null when nothing can be reverted.",
    )
    fields: list[RevertFieldResponse] = Field(
        default_factory=list, description="Per-field plan, for an update."
    )
    blocked: str | None = Field(
        default=None, description="Why the entry can't be reverted at all."
    )
    blocker: BlockerResponse | None = Field(
        default=None,
        description="When a deleted record can't come back yet, what to restore first.",
    )
    can_apply: bool
    has_conflicts: bool

    @classmethod
    def from_dto(cls, dto: RevertPlanDTO) -> RevertPlanResponse:
        return cls(**dto.to_dict())


class RevertResultResponse(BaseModel):
    audit_id: str
    entity_id: str
    kind: str
    applied: list[str] = Field(
        description="Names of the fields that were put back (an update only)."
    )


class BatchRevertRequest(BaseModel):
    force: bool = Field(
        default=False,
        description="Also overwrite fields that were edited since the bulk edit.",
    )


class BatchRevertResponse(BaseModel):
    batch_id: str
    entries: int = Field(description="Changes in the bulk edit.")
    applied: int = Field(description="Changes undone (or that would be).")
    conflicts: int = Field(
        description="Changes with a field edited since; without `force` those "
        "fields are left as they are now."
    )
    same: int = Field(description="Changes with nothing left to undo.")
    left: int = Field(description="Changes that can't be undone.")
    reasons: list[dict[str, str]] = Field(
        description="The first of those left, as `record_id` and `reason`."
    )
    records: int = Field(default=0, description="Distinct records involved.")
    fields: int = Field(default=0, description="Fields put back (or that would be).")
    not_undone: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Changes that are not to records, so not undone: `kind`, "
        "`action` and `count`.",
    )


class RevertAfterRequest(BaseModel):
    anchor: str = Field(
        description="The id of an entry or batch, as in `/audit/events`: "
        "everything written after it is undone."
    )
    filter: str | None = Field(
        default=None, description="The history filter, as for `/audit/events`."
    )
    q: str | None = Field(default=None, description="Text filter, as for events.")


class PaginatedAuditLogResponse(BaseModel):
    items: list[AuditLogResponse]
    total: int
    offset: int
    limit: int


# --- Status ---


class DBStatusResponse(BaseModel):
    ok: bool = True


# --- Database management ---


class MigrationStatusResponse(BaseModel):
    current_revision: str | None
    head_revision: str | None
    up_to_date: bool
    error: str | None = None


class DockerStatusResponse(BaseModel):
    name: str
    exists: bool
    running: bool
    volume_exists: bool


class DbStatusResponse(BaseModel):
    url: str
    dialect: str
    docker_managed: bool
    migration: MigrationStatusResponse
    docker: DockerStatusResponse | None


class SetDbUrlRequest(BaseModel):
    url: str


class MoveTargetRequest(BaseModel):
    kind: Literal["sqlite", "docker", "postgres"] = Field(
        description=(
            "Where to move to: 'sqlite' (a new file in the project), 'docker' "
            "(this project's Civex-managed PostgreSQL container) or 'postgres' "
            "(a PostgreSQL server you run)."
        )
    )
    url: str | None = Field(
        default=None,
        description="Full connection URL, for kind 'postgres' (instead of the fields below).",
    )
    path: str | None = Field(
        default=None,
        description="File to create, for kind 'sqlite'. Defaults to a new file in _civex/.",
    )
    host: str | None = Field(
        default=None, description="Server host, for kind 'postgres'."
    )
    port: int = Field(default=5432, description="Server port, for kind 'postgres'.")
    database: str | None = Field(
        default=None, description="Database name, for kind 'postgres'."
    )
    user: str | None = Field(
        default=None, description="User name, for kind 'postgres'."
    )
    password: str | None = Field(
        default=None, description="Password, for kind 'postgres'."
    )


class ConnectionCheckResponse(BaseModel):
    ok: bool = Field(description="Whether a connection was made.")
    error: str | None = Field(
        default=None, description="Why not, in plain words, when ok is false."
    )


class DatabaseSummaryResponse(BaseModel):
    label: str = Field(
        description="'SQLite file', 'Docker PostgreSQL' or 'PostgreSQL server'."
    )
    dialect: str = Field(description="'sqlite' or 'postgresql'.")
    location: str = Field(description="Where it is, with any password hidden.")
    reachable: bool = Field(description="Whether it could be read.")
    error: str | None = Field(default=None, description="Why not, when unreachable.")
    records: int = Field(description="Number of records.")
    rows: int = Field(description="Rows across every table.")
    size_bytes: int | None = Field(
        default=None, description="On-disk size, when known."
    )


class MovePreflightResponse(BaseModel):
    source: DatabaseSummaryResponse = Field(description="The database now in use.")
    target: DatabaseSummaryResponse = Field(description="The destination.")
    target_label: str = Field(description="Kind of destination, for display.")
    can_proceed: bool = Field(description="False when `problems` is not empty.")
    problems: list[str] = Field(description="Reasons the move can't go ahead.")
    warnings: list[str] = Field(description="Things worth knowing that don't block it.")
    estimate_seconds: int = Field(description="Rough time the copy will take.")


class MoveProgressResponse(BaseModel):
    phase: str = Field(description="'copy', 'verify' or 'finalize'.")
    table: str | None = Field(default=None, description="Table being copied.")
    rows_done: int = Field(description="Rows copied so far.")
    rows_total: int = Field(description="Rows to copy in all.")
    tables_done: int = Field(description="Tables finished.")
    tables_total: int = Field(description="Tables to copy.")
    message: str = Field(description="What it is doing, for display.")


class MoveRecordResponse(BaseModel):
    id: str = Field(description="Identifier of the move.")
    started_at: str = Field(description="When it started (ISO 8601).")
    finished_at: str | None = Field(default=None, description="When it ended.")
    status: Literal["running", "done", "failed", "cancelled"] = Field(
        description="Outcome. Only 'done' means the project now uses the new database."
    )
    source_label: str = Field(description="Kind of database moved from.")
    source_location: str = Field(description="Where it was, password hidden.")
    target_label: str = Field(description="Kind of database moved to.")
    target_location: str = Field(description="Where it is, password hidden.")
    seconds: float | None = Field(default=None, description="How long the copy took.")
    counts: dict[str, int] = Field(description="Rows copied per table.")
    error: str | None = Field(default=None, description="Why it didn't finish.")
    problems: list[str] = Field(
        description="What didn't match, if verification failed."
    )
    reverted_at: str | None = Field(
        default=None, description="When it was undone, if it was."
    )


class MoveJobResponse(BaseModel):
    id: str = Field(description="Job id to poll.")
    status: Literal["running", "done", "failed", "cancelled"] = Field(
        description="State of the move."
    )
    progress: MoveProgressResponse = Field(description="Latest progress.")
    error: str | None = Field(
        default=None, description="Why it failed or was cancelled."
    )
    record: MoveRecordResponse | None = Field(
        default=None, description="The history entry, once the move has ended."
    )


# --- Legal ---


class LicenseResponse(BaseModel):
    text: str


class PolicyResponse(BaseModel):
    stem: str
    title: str
    content: str


# --- UI settings ---


class ShortcutResponse(BaseModel):
    exists: bool = Field(
        description="Whether the Desktop shortcut for this project is there."
    )
    path: str | None = Field(
        default=None, description="Where it is (or would be), when there is a Desktop."
    )


class UISettingsResponse(BaseModel):
    show_advanced: bool


class UpdateUISettingsRequest(BaseModel):
    show_advanced: bool


class MapSettingsResponse(BaseModel):
    tile_url: str | None = Field(
        description=(
            "XYZ tile URL for the location editor's street-level map, with "
            "{z}, {x} and {y} placeholders. Null means the editor uses only "
            "its bundled coastlines."
        )
    )
    attribution: str | None = Field(
        description="Credit shown on the map for the tile provider, as plain text."
    )


class UpdateMapSettingsRequest(BaseModel):
    tile_url: str | None = Field(
        description="XYZ tile URL (http or https, with {z}, {x}, {y}), or null to clear."
    )
    attribution: str | None = Field(
        default=None, description="Plain-text credit for the provider, or null."
    )


class RetentionSettingsResponse(BaseModel):
    purge_after_days: int = Field(
        description="Deleted items can be restored for this many days. A "
        "clean-up only deletes them permanently after that when "
        "`auto_purge_deleted` is on."
    )
    auto_purge_deleted: bool = Field(
        description="Whether a clean-up permanently deletes items deleted more "
        "than `purge_after_days` ago."
    )
    audit_days: int | None = Field(
        description="Change history older than this many days is removed by a "
        "clean-up. Null keeps it forever."
    )
    run_days: int | None = Field(
        description="Finished workflow runs, with their step logs, older than "
        "this many days are removed by a clean-up. Null keeps them forever."
    )
    values_days: int | None = Field(
        description="The values of record changes older than this many days are "
        "dropped, once a day: who changed what and when is kept, but the change "
        "can no longer be shown field by field or undone. Null keeps them "
        "forever. Default 365."
    )


class UpdateRetentionSettingsRequest(BaseModel):
    """Only the fields sent are changed; send null for `audit_days`,
    `run_days` or `values_days` to keep that kind forever."""

    purge_after_days: int | None = Field(default=None, ge=1)
    auto_purge_deleted: bool | None = None
    audit_days: int | None = Field(default=None, ge=1)
    run_days: int | None = Field(default=None, ge=1)
    values_days: int | None = Field(default=None, ge=1)


class RetentionRunRequest(BaseModel):
    dry_run: bool = Field(default=True, description="Only count what would be removed.")
    from_settings: bool = Field(
        default=False,
        description="Apply the retention settings (each kind left at keep-forever "
        "is left alone).",
    )
    deleted_before: datetime | None = Field(
        default=None,
        description="Permanently delete everything deleted before this.",
    )
    audit_before: datetime | None = Field(
        default=None,
        description="Remove change history before this (not about anything that "
        "can still be restored, and with a remote, not yet pushed).",
    )
    runs_before: datetime | None = Field(
        default=None,
        description="Remove finished workflow runs, with their step logs, before this.",
    )


class ForgetPurgedRequest(BaseModel):
    dry_run: bool = Field(
        default=True, description="Only count the entries that would be deleted."
    )


class ForgetPurgedResponse(BaseModel):
    dry_run: bool
    entries: int = Field(
        description="History entries about records that no longer exist."
    )


class RetentionReportResponse(BaseModel):
    dry_run: bool
    deleted_records: int
    deleted_collections: int
    deleted_schemas: int
    skipped: list[str] = Field(
        description="Deleted things that could not be removed, with why."
    )
    audit_entries: int
    audit_batches: int
    audit_kept_restorable: int = Field(
        description="Older history kept because it is about something that can "
        "still be restored."
    )
    audit_kept_unsynced: int = Field(
        description="Older history kept because it has not been synced yet."
    )
    audit_kept_first_and_last: int = Field(
        default=0,
        description="Older history kept because it is a thing's creation or its "
        "latest entry, which are kept however old.",
    )
    runs: int
    run_steps: int
    values_thinned: int = Field(
        default=0,
        description="Record changes older than `values_days` whose values were "
        "dropped (who, what and when are kept).",
    )
    anything: bool

    @classmethod
    def from_dto(cls, dto: RetentionReportDTO) -> RetentionReportResponse:
        return cls(**dto.to_dict())


# --- Analytics ---


class RecordCountResponse(BaseModel):
    dataset: str
    schema_name: str
    count: int

    @classmethod
    def from_dto(cls, d: RecordCount) -> RecordCountResponse:
        return cls(dataset=d.dataset, schema_name=d.schema, count=d.count)


class RecordCountsResponse(BaseModel):
    items: list[RecordCountResponse]


class RecordGrowthPointResponse(BaseModel):
    bucket: str = Field(description="ISO date the bucket starts on.")
    dataset: str
    schema_name: str
    count: int

    @classmethod
    def from_dto(cls, d: RecordGrowthPoint) -> RecordGrowthPointResponse:
        return cls(
            bucket=d.bucket, dataset=d.dataset, schema_name=d.schema, count=d.count
        )


class RecordGrowthResponse(BaseModel):
    bucket: str = Field(description="Bucket size applied: day, week, or month.")
    items: list[RecordGrowthPointResponse]


class JobStatusPointResponse(BaseModel):
    bucket: str
    status: str
    count: int

    @classmethod
    def from_dto(cls, d: JobStatusPoint) -> JobStatusPointResponse:
        return cls(bucket=d.bucket, status=d.status, count=d.count)


class JobStatusCountsResponse(BaseModel):
    bucket: str
    items: list[JobStatusPointResponse]


class DurationHistogramBinResponse(BaseModel):
    label: str = Field(description="Duration bucket, e.g. '1-2s' or '30s+'.")
    count: int


class DurationPercentileMarkerResponse(BaseModel):
    label: str = Field(description="e.g. 'p50', 'p90', 'p99'.")
    bin_label: str = Field(
        description="Which histogram bucket this percentile falls in."
    )


class JobDurationStatsResponse(BaseModel):
    count: int = Field(description="Number of step executions the stats are over.")
    avg_seconds: float | None
    min_seconds: float | None
    max_seconds: float | None
    p50_seconds: float | None
    p90_seconds: float | None
    p99_seconds: float | None
    bins: list[DurationHistogramBinResponse] = Field(
        description="Duration distribution, bucketed into fixed-width ranges."
    )
    percentile_markers: list[DurationPercentileMarkerResponse] = Field(
        description="Which bucket each of p50/p90/p99 falls in, for a chart "
        "to draw as reference lines over `bins`."
    )

    @classmethod
    def from_dto(cls, d: DurationDistribution) -> JobDurationStatsResponse:
        return cls(
            count=d.stats.count,
            avg_seconds=d.stats.avg_seconds,
            min_seconds=d.stats.min_seconds,
            max_seconds=d.stats.max_seconds,
            p50_seconds=d.stats.p50_seconds,
            p90_seconds=d.stats.p90_seconds,
            p99_seconds=d.stats.p99_seconds,
            bins=[
                DurationHistogramBinResponse(label=b.label, count=b.count)
                for b in d.bins
            ],
            percentile_markers=[
                DurationPercentileMarkerResponse(label=m.label, bin_label=m.bin_label)
                for m in d.percentile_markers
            ],
        )


class StepFailurePointResponse(BaseModel):
    bucket: str
    plugin: str
    count: int

    @classmethod
    def from_dto(cls, d: StepFailurePoint) -> StepFailurePointResponse:
        return cls(bucket=d.bucket, plugin=d.plugin, count=d.count)


class StepFailureCountsResponse(BaseModel):
    bucket: str
    items: list[StepFailurePointResponse]


class TriggerBreakdownPointResponse(BaseModel):
    trigger: str = Field(
        description="One of: record_created, record_updated, schedule, "
        "workflow_finished, manual."
    )
    count: int

    @classmethod
    def from_dto(cls, d: TriggerBreakdownPoint) -> TriggerBreakdownPointResponse:
        return cls(trigger=d.trigger, count=d.count)


class TriggerBreakdownResponse(BaseModel):
    items: list[TriggerBreakdownPointResponse]


class AuditEventPointResponse(BaseModel):
    bucket: str
    action: str = Field(description="One of: create, update, delete, purge.")
    entity_type: str = Field(description="One of: record, schema, field, dataset.")
    count: int

    @classmethod
    def from_dto(cls, d: AuditEventPoint) -> AuditEventPointResponse:
        return cls(
            bucket=d.bucket, action=d.action, entity_type=d.entity_type, count=d.count
        )


class AuditEventCountsResponse(BaseModel):
    bucket: str
    items: list[AuditEventPointResponse]


class TokenUsageBucketResponse(BaseModel):
    bucket: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int

    @classmethod
    def from_dto(cls, d: TokenUsageBucket) -> TokenUsageBucketResponse:
        return cls(
            bucket=d.bucket,
            provider=d.provider,
            model=d.model,
            input_tokens=d.input_tokens,
            output_tokens=d.output_tokens,
        )


class AiTokenUsageResponse(BaseModel):
    bucket: str
    items: list[TokenUsageBucketResponse]


class RestrictionDescriptorResponse(BaseModel):
    key: str = Field(description="Key in a field's `restrictions` dict.")
    label: str = Field(description="Name shown beside the control.")
    control: str = Field(
        description=(
            "Which editor to show: number, integer, bytes, choices, accept, "
            "filename_template, schema, timezone, date_bound, datetime_bound, "
            "unit, precision, geometry_types, bbox, from_filename, formula "
            "(an expression), formula_result (what it gives) or decimals."
        )
    )
    help: str = Field(description="One sentence of guidance; may be empty.")


class FieldTypeDescriptorResponse(BaseModel):
    type: str = Field(description="The field type name, as used in `type`.")
    label: str = Field(description="Plain-language name of the type.")
    description: str = Field(description="What the type is for.")
    stored_as: str = Field(description="How a value is held, in plain language.")
    entry_hint: str = Field(
        description="One line of guidance shown beside the input on the record page."
    )
    example: str = Field(description="An example value as a person would type it.")
    restrictions: list[RestrictionDescriptorResponse] = Field(
        description="The rules a field of this type can carry, in display order."
    )
    supports_default: bool = Field(
        description="Whether a default value can be set when creating the field."
    )
    searchable: bool = Field(
        description="Whether a text search looks in values of this type."
    )
    measures: list[str] = Field(
        description="What a summary can work out over a field of this type "
        "(besides 'count', which counts records)."
    )
    grouping: str | None = Field(
        description="How a summary groups by a field of this type: 'value', "
        "'bin' (or ranges of a width), 'bucket' (or a period: 'buckets'), 'each' "
        "(each item of a list), or null (it can't)."
    )
    buckets: list[str] = Field(description="The periods a 'bucket' grouping offers.")
    computed: bool = Field(
        default=False,
        description="Worked out from other fields when read, never stored (a "
        "formula): it can't be typed in, filtered or sorted by.",
    )


class FieldKindResponse(BaseModel):
    key: str = Field(description="Stable identifier of the kind.")
    label: str = Field(description="Name shown in the field-kind picker.")
    type: str = Field(description="The field type a field of this kind is created as.")
    description: str = Field(description="What the kind is for.")
    focus: str | None = Field(
        description="Restriction key the editor should lead with, if any."
    )


class SummaryMeasureResponse(BaseModel):
    key: str = Field(description="The measure's name, as a summary request writes it.")
    label: str = Field(description="Its plain name.")
    help: str = Field(description="What it is, in a sentence.")


class FieldTypesResponse(BaseModel):
    types: list[FieldTypeDescriptorResponse] = Field(
        description="Every field type, with the rules each can carry."
    )
    kinds: list[FieldKindResponse] = Field(
        description="The 'what kind of data is this?' picker, in display order."
    )
    summary_measures: list[SummaryMeasureResponse] = Field(
        description="Every measure a summary can work out, in the order offered."
    )

    @classmethod
    def build(cls) -> FieldTypesResponse:
        from dataclasses import asdict

        from civex.domain.field_descriptors import FIELD_KINDS, FIELD_TYPES
        from civex.domain.summary import MEASURE_HELP, MEASURES

        return cls(
            types=[
                FieldTypeDescriptorResponse.model_validate(asdict(d))
                for d in FIELD_TYPES.values()
            ],
            kinds=[FieldKindResponse.model_validate(asdict(k)) for k in FIELD_KINDS],
            summary_measures=[
                SummaryMeasureResponse(key=k, label=label, help=MEASURE_HELP[k])
                for k, label in MEASURES.items()
            ],
        )


# --- File access (names and folders for stored files) ---


class TableRequest(BaseModel):
    """A table made beside the files (or instead of them). What it is comes from
    three choices: which records are its rows ('kind'), where it is written
    ('where': once at the top, or in the folder of each record of a kind) and its
    columns. Leave 'kind' out for one table per kind of record the export holds."""

    format: Literal["csv", "tsv", "xlsx", "json", "jsonl"] = Field(
        default="csv", description="The file format of the table."
    )
    columns: list[str] | None = Field(
        default=None,
        description="Which columns, in order: field names, 'ref_field.target_field' "
        "joins, or 'id', 'schema', 'created_at', 'updated_at'. Omit for the id and "
        "every field. When the records are of several kinds, each kind's table "
        "takes the columns it has.",
    )
    name: str | None = Field(
        default=None,
        description="The file's name without its extension. With 'kind' it is a "
        "template over the folder's record ('{schema}', '{id}' and its fields); "
        "without, the name when there is just one table. Omit to name it for what "
        "it holds ('Selections') or, for a record's own fields, 'Metadata'.",
    )
    kind: str | None = Field(
        default=None,
        description="The schema whose records are the rows: the records the export "
        "takes, the ones above them, and (with 'below') the ones beneath. Omit for "
        "one table per kind the export holds, written at the top.",
    )
    where: str | None = Field(
        default=None,
        description="Write the table in the folder of each record of this schema, "
        "holding the 'kind' records that are that record or beneath it. The same "
        "as 'kind' gives each record its own table. Omit to write it once, at the "
        "top. Needs the 'tree' layout.",
    )
    shape: Literal["rows", "fields"] = Field(
        default="rows",
        description="'rows': a row per record. 'fields': the fields of one record "
        "as field/value pairs (a metadata sheet); needs 'where' to equal 'kind'.",
    )
    skip_empty: bool = Field(
        default=True,
        description="False also writes a table (just its header) in a folder that "
        "has no rows.",
    )


class FileSelectionRequest(BaseModel):
    """Which files: the records a query selects, or exactly `record_ids`."""

    collection: str | None = Field(default=None, description="Only this collection.")
    schema_name: str | None = Field(
        default=None, description="Only records of this schema."
    )
    within: str | None = Field(
        default=None,
        description="A record (id or prefix): its files and those of everything "
        "beneath it. Paths start below it. With 'schema_name', only that schema's "
        "records under it.",
    )
    filter: dict[str, Any] | None = Field(
        default=None, description="A filter tree, as for listing records."
    )
    where: list[str] = Field(default_factory=list, description="'field=value' terms.")
    search: str | None = Field(
        default=None, description="Text to look for in the records' values."
    )
    search_fields: list[str] | None = Field(
        default=None,
        description="Look for 'search' only in these fields of 'schema_name'.",
    )
    record_ids: list[str] | None = Field(
        default=None,
        description="Exactly these records (the rows ticked in a list); the other "
        "selectors are then ignored.",
    )
    fields: list[str] | None = Field(
        default=None, description="Only these file fields; omit for every one."
    )
    below: bool = Field(
        default=False,
        description="Also take the files of every record beneath each selected "
        "one (the selected encounters, and everything inside them). Without it, "
        "only the selected records' own files.",
    )
    with_within: bool = Field(
        default=False,
        description="With `within` and `schema_name`: also the files of the "
        "`within` record itself (a list of what a record contains, taking the "
        "record's own files too).",
    )
    kinds: list[str] | None = Field(
        default=None,
        description="Only records of these kinds (schema names), when 'schema_name' "
        "is not given: how a preview of an export that takes any kind beneath a "
        "schema stays within that schema's own tree.",
    )
    base: str | None = Field(
        default=None,
        description="A record (id or prefix) that paths start below; defaults to "
        "'within'.",
    )
    layout: Literal["tree", "grouped", "flat"] = Field(
        default="tree",
        description="'tree' puts each file in a folder per record above it; "
        "'grouped' gathers the files of the records that hold them into one "
        "folder named for their kind (Encounter/Recording/Selections/...); "
        "'flat' puts every file in one folder. Names that clash in a shared "
        "folder are told apart by the record that owns each. A saved view "
        "carries its own (files_layout); sending this with 'view' overrides it.",
    )
    view: str | None = Field(
        default=None,
        description="A saved view as 'schema/view': its filter, its file columns "
        "and its layout become the selection ('collection' and 'within' still "
        "narrow it).",
    )
    export: str | None = Field(
        default=None,
        description="An export saved with a schema, as 'schema/name': its kind of "
        "record, file fields, filter, layout and tables become the selection, run in "
        "'collection' and/or within the record 'within'. Sending 'layout', 'tables' "
        "or 'files' overrides what it has.",
    )
    sort: list[dict[str, Any]] | None = Field(
        default=None,
        description="The order of the records, and so of the rows of a table: "
        "[{'field': name, 'direction': 'asc'|'desc'}, ...].",
    )
    tables: list[TableRequest] | None = Field(
        default=None,
        description="Also make these tables. Each file column in one says where "
        "that file is in the export. Sending it overrides the tables a saved "
        "'export' has; an empty list removes them.",
    )
    files: bool = Field(
        default=True,
        description="False takes the tables alone, with no files (needs 'tables').",
    )


class FilePlanRequest(FileSelectionRequest):
    include_items: bool = Field(
        default=True, description="Send the files too, not just the totals."
    )
    offset: int = Field(default=0, ge=0, description="First file to send.")
    limit: int | None = Field(
        default=None, ge=1, le=5000, description="How many files to send."
    )


class FileExportRequest(FileSelectionRequest):
    mode: Literal["link", "copy"] = Field(
        default="link",
        description="'link' makes a folder on the drive holding most of the "
        "files: read-only hard links to the files there (no extra space) and "
        "copies of the rest. 'copy' makes real copies on one drive ('volume'), "
        "wherever the files are.",
    )
    volume: str | None = Field(
        default=None,
        description="For 'copy': the drive to copy onto (a volume name); the "
        "project folder if omitted. Ignored for 'link', which goes where the "
        "files are.",
    )
    name: str | None = Field(
        default=None,
        description="Names the folder: <where>/exports/<name>. The same name "
        "reuses the same folder.",
    )
    dest: str | None = Field(
        default=None,
        description="Advanced: a folder to build in, empty or an earlier export, "
        "instead of civex's own exports folder. Overrides 'name' and 'volume'. "
        "For 'link' it must be on the drive holding the files.",
    )
    allow_partial: bool = Field(
        default=False,
        description="Go ahead without files that can't be reached. Without it, "
        "a selection with unreachable files answers 409 and builds nothing.",
    )
    open: bool = Field(
        default=False,
        description="Show the folder in the file manager, if the request came "
        "from the server's own machine.",
    )


class RemoveExportsRequest(BaseModel):
    paths: list[str] = Field(
        description="Export folders to delete, as listed by GET /file-access/exports."
    )


class FilePickRequest(FileSelectionRequest):
    place: str | None = Field(
        default=None,
        description="Only files in this place: a drive's name, `server` (only on "
        "the server), `missing`, or the groups `here` (on a drive that can be read "
        "now) and `unreachable` (on one that can't).",
    )
    server: str | None = Field(
        default=None,
        description="Only files the server has (`sent`) or hasn't (`unsent`: on a "
        "drive here, not sent yet), while this project follows a server.",
    )
    name: str | None = Field(
        default=None,
        description="Only files whose name, or whose record's name, contains this.",
    )
    shas: list[str] | None = Field(
        default=None,
        max_length=100_000,
        description="Only these files (by content hash), e.g. the ticked rows: "
        "each with every use of it in the selection. Records outside the "
        "selection that use the same file are not picked.",
    )
    used_by: list[int] | None = Field(
        default=None,
        description="Only files used by exactly one of these numbers of live "
        "records (anywhere, not only in the selection).",
    )


class FileListRequest(FilePickRequest):
    order: str = Field(
        default="path",
        description="path or record (the order the records were added, as "
        "the records list has them), name (the name a file was added under), "
        "size or place; a leading '-' reverses it.",
    )
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=1000)


class FileGatherRequest(FilePickRequest):
    volume: str = Field(
        description="The drive (volume name) to gather the selection's files "
        "onto. Only the files in the selection move, not the rest of their "
        "collections.",
    )


class FileZipRequest(FileSelectionRequest):
    name: str | None = Field(
        default=None, description="Names the download: <name>.zip. Defaults to 'files'."
    )
    allow_partial: bool = Field(
        default=False,
        description="Zip what can be reached; the archive then holds MISSING.txt.",
    )


# --- Exports saved with a schema ---


class ExportDefinitionResponse(BaseModel):
    id: str
    schema_id: str
    schema_name: str = Field(description="The schema the export is saved with.")
    name: str
    holder: str | None = Field(
        default=None,
        description="The kind of record that holds the files; null means any "
        "kind beneath the schema.",
    )
    fields: list[str] = Field(
        description="The file fields exported; empty means every file field."
    )
    filter_tree: dict[str, Any] | None = Field(
        default=None,
        description="A filter on the records that hold the files (same shape as "
        "the records 'filter' parameter).",
    )
    files_layout: Literal["tree", "grouped", "flat"]
    include_files: bool = Field(
        default=True, description="False: the export is tables alone."
    )
    tables: list[TableRequest] = Field(
        default_factory=list, description="The tables made beside the files."
    )
    method: Literal["link", "copy", "zip"] = Field(
        default="link",
        description="How a run hands it over: 'link' (a folder of links on the "
        "files' drive), 'copy' (real copies on a drive) or 'zip' (one file).",
    )
    volume: str | None = Field(
        default=None,
        description="For 'copy': the drive to copy onto; null is the project folder.",
    )

    @classmethod
    def from_dto(cls, dto: "ExportDefinitionDTO") -> "ExportDefinitionResponse":
        return cls(
            id=str(dto.id),
            schema_id=str(dto.schema_id),
            schema_name=dto.schema_name,
            name=dto.name,
            holder=dto.holder,
            fields=dto.fields,
            filter_tree=dto.filter_tree,
            files_layout=dto.files_layout,  # type: ignore[arg-type]
            include_files=dto.include_files,
            tables=[TableRequest(**t) for t in dto.tables],
            method=dto.method,  # type: ignore[arg-type]
            volume=dto.volume,
        )


class CreateExportDefinitionRequest(BaseModel):
    name: str = Field(description="What the export is called, in your own words.")
    holder: str | None = Field(
        default=None,
        description="The kind of record that holds the files: the schema itself "
        "or a kind beneath it. Omit for any kind beneath.",
    )
    fields: list[str] = Field(
        default_factory=list,
        description="File fields to export; empty means every file field.",
    )
    filter_tree: dict[str, Any] | None = Field(
        default=None,
        description="A filter on the records that hold the files; needs 'holder'.",
    )
    files_layout: Literal["tree", "grouped", "flat"] = Field(
        default="tree",
        description="'tree': a folder per record above each file; 'grouped': the "
        "records that hold the files share one folder named for their kind "
        "(Encounter/Recording/Selections/...); 'flat': every file in one folder.",
    )
    include_files: bool = Field(
        default=True, description="False makes the export tables alone."
    )
    tables: list[TableRequest] = Field(
        default_factory=list, description="Also make these tables."
    )
    method: Literal["link", "copy", "zip"] = Field(
        default="link",
        description="How a run hands it over: 'link' (a folder of links on the "
        "files' drive), 'copy' (real copies on a drive) or 'zip' (one file).",
    )
    volume: str | None = Field(
        default=None,
        description="For 'copy': the drive to copy onto; omit for the project folder.",
    )


class UpdateExportDefinitionRequest(BaseModel):
    rename: str | None = Field(default=None, description="New name.")
    holder: str | None = Field(
        default=None, description="Change the kind; send null for 'any beneath'."
    )
    fields: list[str] | None = Field(
        default=None, description="Replace the file fields; omit to leave as is."
    )
    filter_tree: dict[str, Any] | None = Field(
        default=None, description="Replace the filter; send null to clear it."
    )
    files_layout: Literal["tree", "grouped", "flat"] | None = Field(
        default=None, description="Change the layout; omit to leave as is."
    )
    include_files: bool | None = Field(
        default=None, description="Take the files or not; omit to leave as is."
    )
    tables: list[TableRequest] | None = Field(
        default=None,
        description="Replace the tables; send an empty list to remove them.",
    )
    method: Literal["link", "copy", "zip"] | None = Field(
        default=None, description="Change how it is handed over; omit to leave as is."
    )
    volume: str | None = Field(
        default=None,
        description="For 'copy': the drive to copy onto; send null for the project folder.",
    )


class TrialOnRecord(BaseModel):
    record_id: str = Field(description="The record it was tried on.")
    name: str | None = Field(
        default=None, description="That record's name, as people see it."
    )
    result: WorkflowTrialResponse | None = Field(
        default=None,
        description="What it would have done; null when it can't run there.",
    )
    problem: str | None = Field(
        default=None,
        description="Why it can't run on this record (deleted, another kind).",
    )
    made_up: bool = Field(
        default=False, description="The record was made up for this trial."
    )


class WorkflowTrialManyResponse(BaseModel):
    trials: list[TrialOnRecord] = Field(
        default_factory=list, description="One per record, in the order tried."
    )
    sampled: bool = Field(
        description="True when the records were picked here: the most recently "
        "changed of the kind it runs on."
    )


class HostedTrialResponse(BaseModel):
    """A trial the host runs on its runner in place of running it here: asked
    for with `POST /workflows/trials` (202), then polled with
    `GET /workflows/trials/{id}` until `status` is completed, failed or cancelled."""

    id: str = Field(description="The trial's id; empty when nothing was started.")
    workflow: str
    status: str = Field(description="pending, running, completed, failed or cancelled.")
    error: str | None = Field(
        default=None,
        description="Why the trial as a whole failed (it took too long, no runner "
        "was free); a step that fails is `ok: false` on its record instead.",
    )
    trials: list[TrialOnRecord] = Field(
        default_factory=list,
        description="One per record the host has an answer for, in the order "
        "asked; on the first answer, the records it can't be tried on.",
    )
    sampled: bool = Field(
        default=False,
        description="On the first answer: the records were picked here, the most "
        "recently changed of the kind it runs on.",
    )
    stage: str | None = Field(
        default=None,
        description="While it has not ended, when the host can tell: queued "
        "(not picked up yet), waiting_for_runner, preparing or running.",
    )
    live: TrialLiveResponse | None = Field(
        default=None,
        description="While it runs, when the host can tell: the record being "
        "tried now and how far each of its steps has got.",
    )


class FieldIndexResponse(BaseModel):
    """A field's index in this computer's database."""

    field_id: str
    field: str = Field(description="The field's key (name).")
    schema_name: str = Field(description="The schema that defines the field.")
    indexed: bool = Field(
        description="Whether the field has (or is about to have) an index."
    )
    reasons: list[str] = Field(
        description=(
            "Why: `unique_key` (part of a uniqueness key, always indexed), "
            "`chosen` (a person asked for it). Empty when not indexed."
        )
    )
    built: bool = Field(
        description="Whether the index is in the database yet (it is built in the background)."
    )
    indexable: bool = Field(
        description="Whether a field of this type can have an index (single values only)."
    )

    @classmethod
    def from_state(cls, state: Any) -> "FieldIndexResponse":
        return cls(
            field_id=str(state.field_id),
            field=state.field_name,
            schema_name=state.schema_name,
            indexed=bool(state.reasons),
            reasons=list(state.reasons),
            built=state.built,
            indexable=state.indexable,
        )


class SetFieldIndexRequest(BaseModel):
    indexed: bool = Field(
        description="Ask for an index on the field (true) or stop asking for one (false)."
    )


class IndexProgressResponse(BaseModel):
    done: int = Field(description="Indexes built so far in this round.")
    total: int = Field(description="Indexes this round builds.")
    schema_label: str = Field(
        description="The kind of record the one being built is on."
    )
    field_label: str = Field(description="The field the one being built is on.")
    waiting: bool = Field(
        description="Waiting for a moment when nobody is saving (SQLite: a build "
        "holds saves back, so it waits for them and gives way to them)."
    )
    yielded: int = Field(
        description="Times a build gave way to a save and started again."
    )


class FieldIndexReportResponse(BaseModel):
    fields: list[FieldIndexResponse] = Field(
        description="Every field that should have an index, built or not."
    )
    stale: list[str] = Field(
        description="Managed indexes nothing wants any more (dropped at the next reconcile)."
    )
    in_step: bool = Field(
        description="Whether the database has exactly the indexes wanted."
    )
    building: bool = Field(
        description="Whether the server is building or dropping indexes now."
    )
    progress: IndexProgressResponse | None = Field(
        default=None, description="How far the server's build has got, while it runs."
    )
    elsewhere: bool = Field(
        default=False,
        description="Another civex process (the CLI's) is updating the indexes now.",
    )
    error: str | None = Field(
        default=None, description="Why the last attempt to keep them in step failed."
    )


class ReleaseRulesRequest(BaseModel):
    only_kinds: list[str] = Field(
        default_factory=list,
        description="Publish only these kinds of file: extensions (`.wav`) or `image/*`, `audio/*`, `video/*`. Empty: every kind.",
    )
    not_kinds: list[str] = Field(
        default_factory=list, description="Leave out these kinds of file."
    )
    max_file_bytes: int | None = Field(
        default=None, ge=0, description="Leave out files larger than this."
    )
    only_file_fields: list[str] = Field(
        default_factory=list,
        description="Publish files only from these fields (`field` or `kind.field`). Empty: every field.",
    )
    leave_out_fields: list[str] = Field(
        default_factory=list,
        description="Leave these fields out altogether, with the files in them and their place in the data dictionary (`field` or `kind.field`).",
    )

    def rules(self) -> ReleaseRules:
        return ReleaseRules(**self.model_dump())


class ReleaseScopeRequest(BaseModel):
    collections: list[str] | None = Field(
        default=None,
        description="Only these collections (by name). Leave out, with no query, for the whole project.",
    )
    query: RecordQueryRequest | None = Field(
        default=None,
        description="Only the records this query lists, and the records above them.",
    )
    records: list[str] | None = Field(
        default=None,
        description="Exactly these records (by id), and the records above them.",
    )
    below: bool = Field(
        default=True,
        description="With `query` or `records`: also every record inside the "
        "ones chosen (an encounter with its recordings). False takes only the "
        "records chosen and those above them.",
    )
    rules: ReleaseRulesRequest | None = Field(
        default=None,
        description="What of those records is published: kinds and sizes of file, file fields, fields left out. Saved in the release's scope.",
    )
    include_workflows: bool = Field(
        default=False,
        description="Also carry the project's workflows and plugins (their "
        "code). Left out unless asked for: a release is of the data, and code "
        "may not be yours to publish.",
    )

    def scope(self) -> ReleaseScope:
        return ReleaseScope(
            collections=self.collections or None,
            query=self.query.to_query() if self.query else None,
            records=self.records or None,
            below=self.below and bool(self.query or self.records),
            rules=self.rules.rules() if self.rules else None,
        )


class ReleaseCaptureResponse(BaseModel):
    """What a release asked for now will hold, taken as it is
    (`POST /releases/captures`). Make the release from it later with
    `POST /releases` and `capture`: it is the data as it was at
    `created_at`, whatever changed in between."""

    id: str
    created_at: str = Field(description="When it was taken: the release's date.")
    created_by: str | None
    scope: dict[str, Any] = Field(description="What it covers, as a release's scope.")
    records: int = Field(description="How many records it holds.")
    feed_seq: int | None = Field(
        description="The server's feed number it was taken at, on a synced project."
    )

    @classmethod
    def from_dto(cls, dto: Any) -> "ReleaseCaptureResponse":
        return cls(**dto.to_dict())


class ImportColumnResponse(BaseModel):
    heading: str = Field(description="The column as the reader names it.")
    label: str = Field(description="The heading to show.")
    key: str = Field(description="The field key the column would become.")
    dtype: str = Field(description="What the first rows look like.")
    blanks: int = Field(description="Blank cells among the first rows.")


class ImportSheetResponse(BaseModel):
    filename: str
    sheets: list[str] = Field(description="An Excel file's sheets; none for text.")
    sheet: str | None
    columns: list[ImportColumnResponse]
    rows: list[list[str]] = Field(description="The first rows, as text.")
    total: int = Field(description="Rows under the headings, in all.")
    delimiters: list[str] = Field(
        default_factory=list,
        description="The separators a text file was read with (detected unless asked); none for Excel.",
    )


class ImportColumnChoice(BaseModel):
    heading: str
    field: str | None = Field(
        default=None, description="The field it goes in; none to leave it out."
    )
    create: bool = Field(default=False, description="Make the field first.")
    dtype: str = Field(default="string", description="The type of a field made.")
    label: str | None = Field(default=None, description="The name of a field made.")


class ImportRunRequest(BaseModel):
    sha256: str
    filename: str
    sheet: str | None = None
    collection: str = Field(description="The collection the records go in.")
    new_collection: bool = Field(
        default=False,
        description="Make the collection, named `collection`, if it isn't there.",
    )
    kind: str = Field(description="The kind of record, by key.")
    kind_label: str | None = Field(
        default=None, description="Makes the kind, named this, if it isn't there."
    )
    columns: list[ImportColumnChoice]
    match_on: list[str] = Field(
        default_factory=list,
        description="Fields a row and a record must agree on to be the same.",
    )
    if_exists: Literal["update", "skip", "add_new"] = "update"
    start: int = Field(default=0, ge=0, description="Rows already dealt with.")
    limit: int = Field(default=1000, ge=1, le=5000, description="Rows in this part.")
    check: bool = Field(
        default=False,
        description="Only say what would happen: nothing is kept, and the "
        "answer is what saving the same rows will give.",
    )

    def spec(self) -> ImportSpec:
        return ImportSpec(
            sha256=self.sha256,
            filename=self.filename,
            sheet=self.sheet,
            collection=self.collection,
            new_collection=self.new_collection,
            kind=self.kind,
            kind_label=self.kind_label,
            columns=[ColumnChoice(**c.model_dump()) for c in self.columns],
            match_on=self.match_on,
            if_exists=self.if_exists,
        )


class ImportBatchResponse(BaseModel):
    start: int
    read: int = Field(description="Rows in this part.")
    created: int
    updated: int
    unchanged: int
    skipped: int
    problems: list[str] = Field(description="Why rows were skipped, by row.")
    done: bool = Field(description="No rows are left after this part.")


# -- a project's design, compared and changed (`domain/design`) ---------------


class DesignChangeResponse(BaseModel):
    """One difference between two designs (`civex.domain.design.DesignChange`)."""

    key: str = Field(description="Names the change for `POST /design/apply`.")
    kind: Literal["add", "remove", "rename", "change"]
    target: Literal["schema", "field", "collection"]
    safe: bool = Field(
        description="Nothing held can stop fitting. A harmful change could make "
        "records held stop fitting, or hide values."
    )
    reason: str = Field(description="What changes, in plain words.")
    schema_name: str | None = Field(default=None, description="The schema it is about.")
    field: str | None = None
    collection: str | None = None
    attr: str | None = Field(default=None, description="What about it changes.")
    before: Any = None
    after: Any = None
    applicable: bool = Field(
        default=True, description="False: it can't be made here (`reason` says why)."
    )
    records: int | None = Field(
        default=None,
        description="Records here it could affect (harmful changes; None: not counted).",
    )
    failed: str | None = Field(
        default=None,
        description="Why it could not be made the last time it was tried (a host "
        "keeping the changes that wait says so here).",
    )

    @classmethod
    def of(cls, c: Any) -> DesignChangeResponse:
        d = c.to_dict()
        d["schema_name"] = d.pop("schema")
        return cls(**d)


class DesignChangesResponse(BaseModel):
    changes: list[DesignChangeResponse]


class DesignApplyResponse(BaseModel):
    applied: list[str] = Field(description="The keys of the changes made.")
    failed: dict[str, str] = Field(description="Key -> why it was not made.")
    base: dict[str, Any] = Field(
        description="The design `base` is at now, the applied changes made to it."
    )


# -- the project's citation (`domain/citation.py`) -----------------------------


class AffiliationModel(BaseModel):
    name: str = Field(description="The organisation's name.")
    ror: str | None = Field(
        default=None,
        description="Its ROR id, kept as https://ror.org/0xxxxxxxx (the bare id is accepted).",
    )


class PartyModel(BaseModel):
    type: Literal["person", "organisation"] = Field(
        default="person", description="A person, or an organisation."
    )
    given: str = Field(default="", description="A person's given names.")
    family: str = Field(
        default="",
        description="A person's family name (one known by a single name: that name).",
    )
    name: str = Field(default="", description="An organisation's name.")
    orcid: str | None = Field(
        default=None,
        description="A person's ORCID, e.g. 0000-0002-1825-0097 (its check character is verified).",
    )
    affiliations: list[AffiliationModel] = Field(
        default_factory=list, description="Where they work, in order."
    )
    role: str | None = Field(
        default=None,
        description="A contributor's DataCite contributor type (e.g. DataCollector); a creator has none.",
    )


class LicenceModel(BaseModel):
    spdx_id: str | None = Field(
        default=None,
        description="An SPDX id civex knows (GET /citation/lists), e.g. CC-BY-4.0: it brings its own name and address. Any other id is taken as the licence's name.",
    )
    name: str | None = Field(
        default=None, description="The licence's name (ignored with an id civex knows)."
    )
    url: str | None = Field(
        default=None, description="Where its text is (ignored with an id civex knows)."
    )


class FundingModel(BaseModel):
    funder_name: str = Field(description="Who paid.")
    funder_id: str | None = Field(
        default=None,
        description="The funder's ROR id or Crossref Funder ID (10.13039/...).",
    )
    funder_id_type: str | None = Field(
        default=None,
        description="ROR or Crossref Funder ID: worked out from funder_id (ignored when sent).",
    )
    award_number: str | None = Field(default=None, description="The grant's number.")
    award_title: str | None = Field(default=None, description="The grant's title.")
    award_uri: str | None = Field(default=None, description="The grant's web address.")


class RelatedIdentifierModel(BaseModel):
    relation: str = Field(description="A DataCite relationType, e.g. IsSupplementTo.")
    identifier: str = Field(description="The other work's identifier.")
    scheme: str = Field(
        description="A DataCite relatedIdentifierType, e.g. DOI or URL."
    )


class CitationModel(BaseModel):
    """A citation: what a release made now freezes a copy of."""

    title: str = Field(default="", description="What the data is.")
    description: str | None = Field(default=None, description="A longer account.")
    creators: list[PartyModel] = Field(
        default_factory=list, description="The authors, in citation order."
    )
    contributors: list[PartyModel] = Field(
        default_factory=list, description="Others who helped, each with a role."
    )
    licence: LicenceModel | None = Field(
        default=None, description="The data's licence."
    )
    keywords: list[str] = Field(
        default_factory=list, description="Words to find it by."
    )
    language: str | None = Field(
        default=None, description="The data's language, as a tag: en, fr, pt-BR."
    )
    funding: list[FundingModel] = Field(default_factory=list, description="Who paid.")
    related_identifiers: list[RelatedIdentifierModel] = Field(
        default_factory=list,
        description="Other works and how this one relates to them.",
    )
    publisher: str | None = Field(
        default=None,
        description="Who publishes it; a deposit at Zenodo says Zenodo when this is blank.",
    )
    resource_type: str = Field(
        default="Dataset", description="What it is: a DataCite resourceTypeGeneral."
    )

    @classmethod
    def from_citation(cls, citation: Any) -> "CitationModel":
        return cls(**citation.to_dict())


class CitationUpdate(BaseModel):
    """The parts of a citation to change; parts not sent stay as they are."""

    title: str | None = Field(default=None, description="What the data is.")
    description: str | None = Field(default=None, description="A longer account.")
    creators: list[PartyModel] | None = Field(
        default=None, description="The authors, in citation order."
    )
    contributors: list[PartyModel] | None = Field(
        default=None, description="Others who helped, each with a role."
    )
    licence: LicenceModel | None = Field(
        default=None, description="The data's licence."
    )
    keywords: list[str] | None = Field(default=None, description="Words to find it by.")
    language: str | None = Field(default=None, description="A language tag: en, pt-BR.")
    funding: list[FundingModel] | None = Field(default=None, description="Who paid.")
    related_identifiers: list[RelatedIdentifierModel] | None = Field(
        default=None, description="Other works and how this one relates to them."
    )
    publisher: str | None = Field(default=None, description="Who publishes it.")
    resource_type: str | None = Field(
        default=None, description="A DataCite resourceTypeGeneral (Dataset)."
    )

    def values(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class CitationListsResponse(BaseModel):
    roles: list[str] = Field(description="DataCite contributor types.")
    relations: list[str] = Field(description="DataCite relation types.")
    schemes: list[str] = Field(description="DataCite related identifier types.")
    resource_types: list[str] = Field(description="What a release may be.")
    licences: dict[str, str] = Field(
        description="Common licences for data: SPDX id -> name (any SPDX id is accepted)."
    )
