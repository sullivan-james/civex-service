from __future__ import annotations

import functools
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone

import uuid
from typing import Any

from civex.domain.charts import Chart, parse_charts
from civex.domain.dtos import (
    BlockerDTO,
    DeletedField,
    FieldDTO,
    NameIssue,
    ResolvedField,
    ResolvedSchema,
    RestorePlanDTO,
    SchemaDeleteImpactDTO,
    SchemaDTO,
)
from civex.domain.exceptions import (
    AlreadyExistsError,
    NotAllowedError,
    NotFoundError,
    ValidationError,
)
from civex.domain import filename_extract, formulas, iris
from civex.domain import geo as geo_domain
from civex.domain import partial_dates, templating, units
from civex.domain.field_descriptors import (
    COMPUTED_DTYPES,
    FIELD_TYPES,
    RestrictionDescriptor,
    restriction_keys,
)
from civex.domain import permissions
from civex.domain.naming import (
    is_slug,
    slugify,
    validate_description,
    validate_name,
)
from civex.domain.permissions import EVERYTHING, Permissions
from civex.domain.timezones import validate_timezone
from civex.domain.uniqueness import UNIQUE_DTYPES, normalise_keys
from civex.services.cascades import States, log_cascade, record_states
from civex.services.progress import Progress
from civex.repositories.protocols import (
    AuditRepository,
    RecordRepository,
    SchemaRepository,
)

VALID_DTYPES = frozenset(
    [
        "integer",
        "float",
        "string",
        "boolean",
        "file",
        "file_list",
        "reference",
        "date",
        "datetime",
        "url",
        "reference_list",
        "tags",
        "geo",
        "longtext",
        "formula",
    ]
)

# Valid `restrictions` keys per dtype -- what RecordService._check_restrictions()
# actually reads. Anything else would be silently ignored at write time,
# letting a field look restricted in the UI while enforcing nothing, so unknown
# keys are rejected up front. Derived from the field descriptors, which are
# also what the web UI renders its editors from, so the two cannot drift.
VALID_RESTRICTION_KEYS: dict[str, frozenset[str]] = restriction_keys()


def _check_control_value(desc: RestrictionDescriptor, value: Any) -> None:
    """The shape every value of a given control has, whatever the type."""
    problem = None
    if desc.control == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            problem = "a number"
    elif desc.control in ("integer", "bytes"):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            problem = "a whole number of at least 1"
    elif desc.control == "choices":
        if not isinstance(value, list) or not all(
            isinstance(c, str) and c.strip() for c in value
        ):
            problem = "a list of non-empty text values"
    elif desc.control == "toggle":
        if not isinstance(value, bool):
            problem = "true or false"
    elif desc.control == "formula":
        if not isinstance(value, str) or not value.strip():
            problem = "an expression"
    elif desc.control == "formula_result":
        if value not in formulas.RESULT_TYPES:
            problem = "one of: " + ", ".join(formulas.RESULT_TYPES)
    elif desc.control == "decimals":
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value <= formulas.MAX_DECIMALS
        ):
            problem = f"a whole number from 0 to {formulas.MAX_DECIMALS}"
    elif desc.control in ("schema", "accept"):
        if not isinstance(value, str) or not value.strip():
            problem = "non-empty text"
    elif desc.control == "from_filename":
        patterns = filename_extract.patterns_of(
            value.get("pattern") if isinstance(value, dict) else None
        )
        if (
            not isinstance(value, dict)
            or set(value) != {"field", "pattern"}
            or not isinstance(value["field"], str)
            or not value["field"].strip()
            or not isinstance(value["pattern"], (str, list))
            or (
                isinstance(value["pattern"], list)
                and len(patterns) != len(value["pattern"])
            )
            or not patterns
            or not all(p.strip() for p in patterns)
        ):
            problem = (
                '{"field": <a file field>, "pattern": <a pattern, or a list '
                "of patterns tried in order>}"
            )
    if problem:
        raise ValidationError(
            f"Restriction '{desc.key}' must be {problem}, got {value!r}"
        )


def _validate_restriction_values(dtype: str, restrictions: dict[str, Any]) -> None:
    """Values of the keys that carry structure: checked once, when the field
    is saved, so `_check_restrictions` can trust them."""
    for desc in FIELD_TYPES[dtype].restrictions if dtype in FIELD_TYPES else ():
        if desc.key in restrictions:
            _check_control_value(desc, restrictions[desc.key])
    units.normalise(restrictions)
    if "precision" in restrictions:
        if restrictions["precision"] not in partial_dates.PRECISIONS:
            raise ValidationError(
                f"Restriction 'precision' must be one of: "
                f"{', '.join(partial_dates.PRECISIONS)}"
            )
    if dtype == "date":
        for key in ("min", "max"):
            bound = restrictions.get(key)
            if bound is None:
                continue
            try:
                partial_dates.period(str(bound))
            except ValueError:
                raise ValidationError(
                    f"Restriction '{key}' must be a year, month or day "
                    f"(2020, 2020-03 or 2020-03-14), got {bound!r}"
                ) from None
    if "geometry_types" in restrictions:
        types = restrictions["geometry_types"]
        bad = (
            [t for t in types if t not in geo_domain.GEOMETRY_TYPES]
            if isinstance(types, list)
            else [types]
        )
        if bad or not types:
            raise ValidationError(
                f"Restriction 'geometry_types' must be a list drawn from: "
                f"{', '.join(geo_domain.GEOMETRY_TYPES)}"
            )
    if "bbox" in restrictions:
        restrictions["bbox"] = geo_domain.validate_bbox(restrictions["bbox"])


def _validate_restriction_keys(dtype: str, restrictions: dict[str, Any] | None) -> None:
    if not restrictions:
        return
    allowed = VALID_RESTRICTION_KEYS.get(dtype, frozenset())
    unknown = sorted(set(restrictions) - allowed)
    if unknown:
        valid = ", ".join(sorted(allowed)) if allowed else "(none)"
        raise ValidationError(
            f"Unknown restriction key(s) {unknown} for type '{dtype}'. Valid keys: {valid}"
        )
    _validate_restriction_values(dtype, restrictions)
    tz = restrictions.get("timezone")
    if tz is not None:
        # Stored verbatim and later handed to ZoneInfo, so it has to be exact.
        if not isinstance(tz, str) or validate_timezone(tz) != tz:
            raise ValidationError(
                f"Restriction 'timezone' must be an IANA zone name with no "
                f"surrounding whitespace, got {tz!r}"
            )


def _validate_filename_template(
    restrictions: dict[str, Any] | None,
    known_field_names: set[str],
    reference_targets: dict[str, set[str]] | None = None,
) -> None:
    """Check a file field's `filename_template` and store it as the stem only:
    a trailing `.{ext}` is dropped (the file's own extension is always added),
    and `{ext}` anywhere else is refused. Fields of the records above
    (inherited) and `{ref.field}` through any reference are allowed."""
    template = (restrictions or {}).get("filename_template")
    if not template:
        return
    assert restrictions is not None
    try:
        stem = templating.check_file_template(template)
        templating.validate(
            stem, known_field_names, templating.BUILTINS_FILE, reference_targets
        )
    except ValidationError as e:
        raise ValidationError(f"filename_template: {e}") from e
    if stem:
        restrictions["filename_template"] = stem
    else:
        del restrictions["filename_template"]


def _validate_from_filename(
    dtype: str,
    restrictions: dict[str, Any] | None,
    known_fields: list[ResolvedField],
) -> None:
    """Check a field's `from_filename` rule: it names a `file` or `file_list`
    field of the schema or one above it, and each of its patterns reads a
    `dtype` (`filename_extract.compile_pattern`). The key's shape was checked
    by `_check_control_value`."""
    rule = filename_extract.rule_of(restrictions)
    if rule is None:
        return
    source_name, patterns = rule
    source = next(
        (rf.field for rf in known_fields if rf.field.name == source_name), None
    )
    if source is None:
        raise ValidationError(
            f"from_filename: there is no field '{source_name}' on this schema "
            "or the ones it inherits from"
        )
    if source.dtype not in ("file", "file_list"):
        raise ValidationError(
            f"from_filename: '{source_name}' is a {source.dtype} field, not a file field"
        )
    for pattern in patterns:
        try:
            filename_extract.compile_pattern(pattern, dtype)
        except ValueError as e:
            raise ValidationError(f"from_filename: {e}") from None


def _template_names(fields: list[ResolvedField]) -> set[str]:
    """The field names a name template may use: every field but a formula,
    which is worked out after a record's name and file names are."""
    return {rf.field.name for rf in fields if rf.field.dtype not in COMPUTED_DTYPES}


def _suggest(name: str) -> str | None:
    """Slugified alternative for a legacy name, or None if nothing survives."""
    try:
        return slugify(name)
    except ValidationError:
        return None


def _check_computed(dtype: str, required: bool, default_value: Any) -> None:
    """A formula holds no value, so it can't be required or have a default."""
    if dtype not in COMPUTED_DTYPES:
        return
    if required:
        raise ValidationError(
            "A formula can't be required: it is worked out, never typed in"
        )
    if default_value is not None:
        raise ValidationError("A formula can't have a default value")


class SchemaResolver:
    """Resolves schemas by id, each at most once for the life of the object.

    Made per operation and dropped with it (it never outlives the request or
    command that created it), so it can't go stale: a list of 50 records of
    one schema resolves that schema once instead of 50 times."""

    def __init__(self, svc: SchemaService) -> None:
        self._svc = svc
        self._done: dict[uuid.UUID, ResolvedSchema | None] = {}

    def prime(self, shape: ResolvedSchema) -> None:
        """Seed a schema the caller has already resolved."""
        self._done[shape.schema.id] = shape

    def __call__(self, schema_id: uuid.UUID) -> ResolvedSchema | None:
        if schema_id not in self._done:
            # include_deleted: records keep pointing at a trashed schema.
            schema = self._svc._repo.get_by_id(schema_id, include_deleted=True)
            self._done[schema_id] = self._svc.resolve(schema) if schema else None
        return self._done[schema_id]


@contextmanager
def _both(first, second):
    with first, second:
        yield


def _one_action(method):
    """Record everything `method` logs as one action (`AuditRepository.operation`):
    a field change also rewrites templates and keys on other things, and an
    authority must take all of that or none of it."""

    @functools.wraps(method)
    def run(self, *args, **kwargs):
        if not self._audit:
            return method(self, *args, **kwargs)
        with self._audit.operation():
            return method(self, *args, **kwargs)

    return run


class SchemaService:
    def __init__(
        self,
        repo: SchemaRepository,
        audit_repo: AuditRepository | None = None,
        record_repo: RecordRepository | None = None,
        permissions: Permissions = EVERYTHING,
    ) -> None:
        self._repo = repo
        self._audit = audit_repo
        self._records = record_repo
        # What the caller may do; asked before any change to the structure.
        self._permissions = permissions
        self._check_chart: Callable[[str, Chart], None] | None = None

    def create(
        self,
        name: str,
        description: str | None = None,
        parent: str | None = None,
        label: str | None = None,
        allow_legacy_name: bool = False,
        term: str | None = None,
        id: uuid.UUID | None = None,
    ) -> SchemaDTO:
        """Make a schema. `id` asks for that id (a bundle read in keeps the
        ids it names); one already taken here gets a new one instead."""
        # allow_legacy_name is for restore/import paths only: a dump taken
        # before slug validation existed must round-trip byte-for-byte, and
        # silently slugifying its names would break the workflow YAML in the
        # same dump that references them.
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        if not allow_legacy_name:
            validate_name(name, "schema name")
        term = iris.validate_term(term)
        description = validate_description(description)
        if self._repo.get_by_name(name):
            raise AlreadyExistsError(f"Schema '{name}' already exists")

        parent_id: uuid.UUID | None = None
        if parent:
            parent_dto = self._repo.get_by_name(parent)
            if not parent_dto:
                raise NotFoundError(f"Parent schema '{parent}' not found")
            parent_id = parent_dto.id

        dto = self._repo.create(
            name=name,
            description=description,
            parent_id=parent_id,
            label=label or None,
            term=term,
            id=id,
        )
        if self._audit:
            self._audit.log_change("create", "schema", dto.id, None, dto.to_dict())
        return dto

    def create_with_fields(
        self,
        name: str,
        description: str | None = None,
        parent: str | None = None,
        fields: list[dict[str, Any]] | None = None,
        label: str | None = None,
        term: str | None = None,
    ) -> SchemaDTO:
        """Create a schema and all of its fields as one unit.

        Lets a single caller (e.g. the AI assistant's create_schema tool) produce
        one proposal/approval instead of one per field.
        """
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        self.create(
            name, description=description, parent=parent, label=label, term=term
        )
        for f in fields or []:
            self.add_field(
                name,
                f["name"],
                f["type"],
                required=f.get("required", False),
                restrictions=f.get("restrictions"),
                default_value=f.get("default"),
                label=f.get("label"),
                description=f.get("description"),
                term=f.get("term"),
            )
        return self.get(name)

    def _whole_project(self) -> None:
        """A change that reaches the records of every collection (deleting or
        restoring a kind, a uniqueness rule over all of them) is for someone who
        can see them all: for anyone else it would skip the ones they cannot see
        and then fail on them, which tells them those exist."""
        if not self._permissions.read_scope().unrestricted:
            raise NotAllowedError("This is only for someone who can see everything.")

    def get(self, name: str) -> SchemaDTO:
        dto = self._repo.get_by_name(name)
        if not dto:
            raise NotFoundError(f"Schema '{name}' not found")
        return dto

    def lookup(self, ref: str) -> SchemaDTO:
        """A live schema by its id or its name. Raises NotFoundError."""
        try:
            dto = self._repo.get_by_id(uuid.UUID(ref))
        except ValueError:
            dto = None
        return dto or self.get(ref)

    def list_all(self) -> list[SchemaDTO]:
        return self._repo.list_all()

    @_one_action
    def add_field(
        self,
        schema_name: str,
        field_name: str,
        dtype: str,
        required: bool = False,
        restrictions: dict[str, Any] | None = None,
        default_value: Any = None,
        label: str | None = None,
        allow_legacy_name: bool = False,
        auto_name: bool = True,
        description: str | None = None,
        term: str | None = None,
        id: uuid.UUID | None = None,
    ) -> FieldDTO:
        """Add a field (with `id` when it is free here: see `create`). With `auto_name` (restore paths turn it off), a schema
        that has no record name template yet is given `{field}` when this is
        its first field that can be written into a name, so a new schema's
        records have a visible, editable name from the start."""
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        if dtype not in VALID_DTYPES:
            raise ValueError(
                f"Unknown dtype '{dtype}'. Choose from: {', '.join(sorted(VALID_DTYPES))}"
            )
        _validate_restriction_keys(dtype, restrictions)
        if not allow_legacy_name:  # see create() for why restore opts out
            validate_name(field_name, "field name")
        _check_computed(dtype, required, default_value)
        term = iris.validate_term(term)
        description = validate_description(description)

        schema = self.get(schema_name)

        if any(f.name == field_name for f in schema.fields):
            raise AlreadyExistsError(
                f"Field '{field_name}' already exists on schema '{schema_name}'"
            )

        known_fields = self.collect_fields(schema)
        known_field_names = _template_names(known_fields)
        if restrictions or dtype in COMPUTED_DTYPES:
            restrictions = dict(restrictions or {})
            _validate_filename_template(
                restrictions, known_field_names, self._reference_targets(schema)
            )
            _validate_from_filename(dtype, restrictions, known_fields)
            if dtype in COMPUTED_DTYPES:
                self._validate_formula(schema, field_name, restrictions)

        field = self._repo.add_field(
            schema_id=schema.id,
            name=field_name,
            dtype=dtype,
            required=required,
            restrictions=restrictions or {},
            default_value=default_value,
            label=label or None,
            description=description or None,
            term=term,
            id=id,
        )
        if self._audit:
            self._audit.log_change("create", "field", field.id, None, field.to_dict())
        if (
            auto_name
            and schema.display_template is None
            and dtype not in templating.UNNAMEABLE_DTYPES
            # Another own nameable field means the template was left empty
            # on purpose (or the old first-value rule is in force): not ours
            # to fill.
            and not any(
                f.dtype not in templating.UNNAMEABLE_DTYPES for f in schema.fields
            )
        ):
            old_dict = schema.to_dict()
            updated = self._repo.update(
                schema.id,
                name=None,
                description=None,
                display_template="{" + field_name + "}",
            )
            if self._audit:
                self._audit.log_change(
                    "update", "schema", updated.id, old_dict, updated.to_dict()
                )
        return field

    def update(
        self,
        name: str,
        new_name: str | None = None,
        description: str | None = None,
        display_template=...,
        label=...,
        term=...,
    ) -> SchemaDTO:
        """Change a schema; `...` (and a `description` of None) leaves that
        part as it is, None or "" clears a label, template or term."""
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        schema = self.get(name)
        validate_description(description)
        if new_name and new_name != name:
            validate_name(new_name, "schema name")
            if self._repo.get_by_name(new_name):
                raise AlreadyExistsError(f"Schema '{new_name}' already exists")
        if display_template is not ... and display_template:
            names = _template_names(self.collect_fields(schema))
            try:
                templating.validate(
                    display_template,
                    names,
                    templating.BUILTINS_RECORD,
                    self._reference_targets(schema),
                )
            except ValidationError as e:
                raise ValidationError(f"display_template: {e}") from e
        old_dict = schema.to_dict()
        extra: dict[str, Any] = (
            {}
            if display_template is ...
            else {"display_template": display_template or None}
        )
        if label is not ...:
            extra["label"] = label or None
        if term is not ...:
            extra["term"] = iris.validate_term(term)
        updated = self._repo.update(
            schema.id, name=new_name, description=description, **extra
        )
        if self._audit:
            self._audit.log_change(
                "update", "schema", updated.id, old_dict, updated.to_dict()
            )
        return updated

    def set_unique_keys(self, name: str, keys: list[list[str]]) -> SchemaDTO:
        """Replace the schema's uniqueness policies. Each key is a list of the
        schema's own field names that no two records may share the values of
        (under the same parent record, or in the same collection at the top
        level). Refused when existing records already break a key being added,
        naming some of them: the policy would be violated from the start."""
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        self._whole_project()
        schema = self.get(name)
        own = {f.name: f for f in schema.fields}
        ids: list[list[str]] = []
        for key in keys:
            if not key:
                raise ValidationError("A uniqueness key needs at least one field")
            if len(set(key)) != len(key):
                raise ValidationError(
                    f"A uniqueness key can't repeat a field: {', '.join(key)}"
                )
            for fname in key:
                f = own.get(fname)
                if f is None:
                    raise NotFoundError(
                        f"Field '{fname}' not found on schema '{name}' "
                        "(a key uses the schema's own fields)"
                    )
                if f.dtype not in UNIQUE_DTYPES:
                    raise ValidationError(
                        f"Field '{fname}' is a {f.dtype} field, which can't be part "
                        f"of a uniqueness key (use one of: "
                        f"{', '.join(sorted(UNIQUE_DTYPES))})"
                    )
            ids.append([str(own[fname].id) for fname in key])
        ids = normalise_keys(ids)

        had = {frozenset(k) for k in schema.unique_keys}
        id_to_name = {str(f.id): f.name for f in schema.fields}
        for key in ids:
            if frozenset(key) in had or self._records is None:
                continue
            groups = self._records.key_duplicates(schema.id, key)
            if groups:
                shown = "; ".join(
                    ", ".join(str(i)[:8] for i in g[:4]) + (" …" if len(g) > 4 else "")
                    for g in groups[:3]
                )
                raise ValidationError(
                    f"Can't require ({', '.join(id_to_name[i] for i in key)}) to be "
                    f"unique: {len(groups)} set(s) of existing records already share "
                    f"those values (e.g. records {shown}). Change or delete the "
                    "duplicates first."
                )

        old_dict = schema.to_dict()
        updated = self._repo.update(
            schema.id, name=None, description=None, unique_keys=ids
        )
        if self._audit and updated.unique_keys != schema.unique_keys:
            self._audit.log_change(
                "update", "schema", updated.id, old_dict, updated.to_dict()
            )
        return updated

    def use_chart_check(self, check: Callable[[str, Chart], None]) -> None:
        """How a chart is held to a kind's fields: the record service's
        `check_chart` (the rule a chart is drawn by), handed over where the
        services are wired since it sits above this one."""
        self._check_chart = check

    def set_charts(self, name: str, charts: list[dict[str, Any]]) -> SchemaDTO:
        """Replace the charts a list of this kind opens with (in order; an
        empty list leaves it with none). Shared by everyone, like a saved
        filter, so it takes the right to write records somewhere, not to
        change the structure. Each is checked as it would
        be drawn: its fields are the kind's own or those of a kind above."""
        self._permissions.require_somewhere(permissions.VIEWS)
        schema = self.get(name)
        parsed = parse_charts(charts)
        for chart in parsed:
            if self._check_chart is not None:
                self._check_chart(schema.name, chart)
        stored = [c.to_dict() for c in parsed]
        if stored == schema.charts:
            return schema
        updated = self._repo.update(
            schema.id, name=None, description=None, charts=stored
        )
        if self._audit:
            self._audit.log_change(
                "update", "schema", updated.id, schema.to_dict(), updated.to_dict()
            )
        return updated

    def _rewrite_charts(
        self,
        owner: SchemaDTO,
        old: str,
        new: str | None,
        may: Callable[[str, SchemaDTO], bool] = lambda kind, schema: True,
    ) -> None:
        """Keep charts in step with a field of `owner` renamed (`new`) or
        deleted (None): on `owner` and every kind beneath it, a chart naming
        the field is rewritten, or dropped when the field is gone. Each kind
        changed is an entry in history, like a rewritten template."""
        for schema in [owner] + [s for s, _ in self.descendants(owner)]:
            current = self._repo.get_by_id(schema.id)
            if current is None or not current.charts or not may("schema", current):
                continue
            shadowed = schema.id != owner.id and any(
                f.name == old for f in current.fields
            )

            def names(key: str) -> tuple[str, str, str]:
                name, sep, how = key.partition(":")
                above, _, field = name.rpartition(".")
                hit = field == old and (
                    above == owner.name or (not above and not shadowed)
                )
                if not hit or new is None:
                    return key, key if not hit else "", ""
                return key, ((above + ".") if above else "") + new + sep + how, ""

            kept: list[dict[str, Any]] = []
            for chart in current.charts:
                out = dict(chart)
                gone = False
                swaps: dict[str, str] = {}
                if "map" in chart:
                    _, to, _ = names(chart["map"])
                    gone = not to
                    out["map"] = to
                else:
                    groups = []
                    for g in chart.get("group_by", []):
                        _, to, _ = names(g)
                        gone = gone or not to
                        swaps[g] = to
                        groups.append(to)
                    measures = []
                    for m in chart.get("measures", []):
                        kind, sep, name = m.partition(":")
                        to = m
                        if sep and kind != "inside":
                            _, renamed, _ = names(name)
                            gone = gone or not renamed
                            to = kind + sep + renamed
                        swaps[m] = to
                        measures.append(to)
                    out["group_by"], out["measures"] = groups, measures
                    if out.get("chart_measure"):
                        out["chart_measure"] = swaps.get(
                            out["chart_measure"], out["chart_measure"]
                        )
                    if out.get("sort"):
                        column = out["sort"]["column"]
                        out["sort"] = {
                            **out["sort"],
                            "column": swaps.get(column, column),
                        }
                if not gone:
                    kept.append(out)
            if kept == current.charts:
                continue
            updated = self._repo.update(
                current.id, name=None, description=None, charts=kept
            )
            if self._audit:
                self._audit.log_change(
                    "update", "schema", current.id, current.to_dict(), updated.to_dict()
                )

    def _reference_targets(self, schema: SchemaDTO) -> dict[str, set[str]]:
        """For each single-record reference field on `schema` (own or inherited)
        that names its target schema, the field names of that target schema.
        These are the `{ref.field}` paths a name template may use."""
        out: dict[str, set[str]] = {}
        for rf in self.collect_fields(schema):
            f = rf.field
            target = (f.restrictions or {}).get("schema")
            if f.dtype != "reference" or not isinstance(target, str):
                continue
            try:
                target_schema = self.get(target)
            except NotFoundError:
                continue
            out[f.name] = _template_names(self.collect_fields(target_schema))
        return out

    def preview_name(
        self,
        schema_name: str,
        template: str,
        values: dict[str, Any] | None = None,
        kind: str = "record",
    ) -> str | None:
        """What `template` would render for a record with `values`, without
        saving anything. Raises ValidationError if the template is not valid
        for this schema. `kind` is "record" (a record's name) or "file" (a
        download name: the stem only, shown with an example extension)."""
        schema = self.get(schema_name)
        names = _template_names(self.collect_fields(schema))
        builtins_allowed = (
            templating.BUILTINS_FILE if kind == "file" else templating.BUILTINS_RECORD
        )
        if kind == "file":
            template = templating.check_file_template(template)
        templating.validate(
            template, names, builtins_allowed, self._reference_targets(schema)
        )
        builtins: dict[str, Any] = {"schema": schema.name, "id": "1a2b3c4d"}
        rendered = templating.render(template, values or {}, builtins, "skip")
        if kind == "file" and rendered:
            return templating.with_extension(rendered, "example.pdf")
        return rendered

    def _template_holders(
        self, target_field: FieldDTO
    ) -> list[
        tuple[SchemaDTO, list[str | None], list[tuple[FieldDTO, list[str | None]]]]
    ]:
        """Everything whose template mentions `target_field`, as
        (schema, display_template_vias, [(file field, its vias)]) rows.

        `display_template_vias` says how a schema's record name template uses
        the field: `None` for directly (`{f}`, or `{f.x}` when `f` is itself a
        reference field), or the name of a reference field `r` of that schema
        when it reaches the field through `{r.f}`. A file field's
        `filename_template` is read the same way.

        A name resolves by field identity (not just text) through the
        inheritance chain, so a schema whose own field of the same name
        shadows an inherited `target_field` is correctly left out.
        """
        results = []
        for schema in self._repo.list_all():
            resolved = {rf.field.name: rf.field for rf in self.collect_fields(schema)}

            def direct(name: str) -> bool:
                found = resolved.get(name.partition(".")[0])
                return found is not None and found.id == target_field.id

            def vias_in(template: str) -> list[str | None]:
                vias: list[str | None] = []
                try:
                    names = templating.referenced_names(template)
                except ValidationError:
                    return vias
                for name in names:
                    base, _, sub = name.partition(".")
                    if direct(name) and None not in vias:
                        vias.append(None)
                    ref = resolved.get(base)
                    target_name = (
                        (ref.restrictions or {}).get("schema") if ref else None
                    )
                    if sub and ref and ref.dtype == "reference" and target_name:
                        try:
                            target_schema = self.get(target_name)
                        except NotFoundError:
                            continue
                        through = {
                            rf.field.name: rf.field.id
                            for rf in self.collect_fields(target_schema)
                        }
                        if through.get(sub) == target_field.id and base not in vias:
                            vias.append(base)
                return vias

            vias = vias_in(schema.display_template or "")
            file_fields = [
                (f, found)
                for f in schema.fields
                if (
                    found := vias_in(
                        (f.restrictions or {}).get("filename_template") or ""
                    )
                )
            ]
            if vias or file_fields:
                results.append((schema, vias, file_fields))
        return results

    def _rewrite_templates(
        self,
        holders: list[
            tuple[SchemaDTO, list[str | None], list[tuple[FieldDTO, list[str | None]]]]
        ],
        rewrite: Any,
    ) -> None:
        """Apply `rewrite(template, via) -> template` to every template in
        `holders` (`via` as in `_template_holders`).

        Each template changed is a change to its schema or field, so it is in
        history like any other edit: a device that only reads history would
        otherwise keep the old name in a template that no longer works."""
        for schema, vias, file_fields in holders:
            if vias:
                template = schema.display_template or ""
                for via in vias:
                    template = rewrite(template, via)
                updated = self._repo.update(
                    schema.id,
                    name=None,
                    description=None,
                    display_template=template or None,
                )
                if self._audit:
                    self._audit.log_change(
                        "update",
                        "schema",
                        schema.id,
                        schema.to_dict(),
                        updated.to_dict(),
                    )
            for f, file_vias in file_fields:
                restrictions = dict(f.restrictions)
                new_template = restrictions["filename_template"]
                for via in file_vias:
                    new_template = rewrite(new_template, via)
                if new_template:
                    restrictions["filename_template"] = new_template
                else:
                    del restrictions["filename_template"]
                changed = self._repo.update_field(f.id, restrictions=restrictions)
                if self._audit:
                    self._audit.log_change(
                        "update", "field", f.id, f.to_dict(), changed.to_dict()
                    )

    def _filename_rule_holders(self, target_field: FieldDTO) -> list[FieldDTO]:
        """Every live field whose `from_filename` rule reads `target_field`'s
        name. Resolved by field identity through the inheritance chain, as
        `_template_holders` does, so a child schema's own field shadowing an
        inherited `target_field` is left alone."""
        if target_field.dtype not in ("file", "file_list"):
            return []
        holders: list[FieldDTO] = []
        for schema in self._repo.list_all():
            resolved = {rf.field.name: rf.field for rf in self.collect_fields(schema)}
            for f in schema.fields:
                rule = filename_extract.rule_of(f.restrictions)
                if rule is None:
                    continue
                found = resolved.get(rule[0])
                if found is not None and found.id == target_field.id:
                    holders.append(f)
        return holders

    def _rewrite_filename_rules(
        self, holders: list[FieldDTO], new_name: str | None
    ) -> None:
        """Point every rule in `holders` at the file field's `new_name`, or drop
        the rule when it is None (the file field is gone). Each is an edit of
        that field, logged like any other."""
        for f in holders:
            restrictions = dict(f.restrictions or {})
            if new_name is None:
                del restrictions["from_filename"]
            else:
                restrictions["from_filename"] = {
                    **restrictions["from_filename"],
                    "field": new_name,
                }
            changed = self._repo.update_field(f.id, restrictions=restrictions)
            if self._audit:
                self._audit.log_change(
                    "update", "field", f.id, f.to_dict(), changed.to_dict()
                )

    def formula_kinds(
        self, schema: SchemaDTO, leave_out: str | None = None
    ) -> tuple[dict[str, str], dict[str, str]]:
        """What a formula on `schema` may read: each name (own and inherited
        fields, `link.field` through a link to one kind) with its kind inside
        a formula (`formulas.KIND_OF_DTYPE`), and with the field type it is
        read as (a formula's being its result). `leave_out` is the formula
        being checked, which can't read itself. A field of a linked record
        that is itself a formula is left out: a link reaches stored values
        only, one step."""
        kinds: dict[str, str] = {}
        dtypes: dict[str, str] = {}

        def add(name: str, f: FieldDTO, allow_formula: bool) -> None:
            if f.dtype in COMPUTED_DTYPES:
                result = (f.restrictions or {}).get("result")
                if allow_formula and result in formulas.KIND_OF_RESULT:
                    kinds[name] = formulas.KIND_OF_RESULT[result]
                    dtypes[name] = result
            elif f.dtype in formulas.KIND_OF_DTYPE:
                kinds[name] = formulas.KIND_OF_DTYPE[f.dtype]
                dtypes[name] = f.dtype

        for rf in self.collect_fields(schema):
            f = rf.field
            if f.name == leave_out or f.name in kinds:
                continue
            add(f.name, f, True)
            target = (f.restrictions or {}).get("schema")
            if f.dtype == "reference" and isinstance(target, str):
                try:
                    target_schema = self.get(target)
                except NotFoundError:
                    continue
                for t in self.collect_fields(target_schema):
                    add(f"{f.name}.{t.field.name}", t.field, False)
        return kinds, dtypes

    def check_formula(
        self,
        schema_name: str,
        restrictions: dict[str, Any],
        field_name: str | None = None,
    ) -> dict[str, Any]:
        """A formula field's rules as saving them would leave them (the result
        type filled in), or ValidationError: the one check behind saving a
        formula and previewing one. `field_name` is the formula being edited,
        if any."""
        rules = dict(restrictions)
        _validate_restriction_keys("formula", rules)
        self._validate_formula(self.get(schema_name), field_name or "", rules)
        return rules

    def _validate_formula(
        self, schema: SchemaDTO, field_name: str, restrictions: dict[str, Any]
    ) -> None:
        """Check a formula field's rules before it is saved, filling in its
        `result` when none is given: the expression reads only fields it can
        (`formula_kinds`), its kinds fit, what it gives fits `result`, and no
        formulas of the schema read each other in a circle."""
        expression = restrictions.get("expression")
        if not expression:
            raise ValidationError("A formula field needs an expression")
        try:
            formula = formulas.parse(expression)
        except ValidationError as e:
            raise ValidationError(f"expression: {e}") from None
        if field_name and any(n.partition(".")[0] == field_name for n in formula.names):
            raise ValidationError(
                f"expression: a formula can't use itself ('{field_name}')"
            )
        kinds, _ = self.formula_kinds(schema, leave_out=field_name)
        try:
            kind = formulas.infer(formula, kinds)
        except ValidationError as e:
            raise ValidationError(f"expression: {e}") from None
        result = restrictions.get("result")
        if result is None:
            result = formulas.RESULT_OF_KIND.get(kind, "string")
            restrictions["result"] = result
        elif not formulas.fits(kind, result):
            raise ValidationError(
                f"The formula gives {formulas.kind_words(kind)}, which can't be "
                f"shown as {result}"
            )
        if result != "float":
            extra = [k for k in ("unit", "decimals") if k in restrictions]
            if extra:
                raise ValidationError(
                    f"{' and '.join(extra)} only apply to a formula giving a "
                    "decimal number"
                )
        restrictions["expression"] = formula.source
        self._check_formula_cycle(schema, field_name, formula)

    def _check_formula_cycle(
        self, schema: SchemaDTO, field_name: str, formula: formulas.Formula
    ) -> None:
        """Refuse a formula that, through the schema's other formulas, ends up
        reading itself. Only the schema's own formulas can: a formula above
        can't read a field below it, and a link reaches no formula."""
        reads: dict[str, set[str]] = {}
        for f in schema.fields:
            if f.dtype not in COMPUTED_DTYPES or f.name == field_name:
                continue
            try:
                other = formulas.parse((f.restrictions or {}).get("expression", ""))
            except ValidationError:
                continue
            reads[f.name] = set(other.names)
        if not field_name:
            # A formula not saved yet: none of the others can read it.
            field_name = "\0"
        reads[field_name] = set(formula.names)
        path: list[str] = []

        def visit(name: str) -> None:
            if name in path:
                circle = path[path.index(name) :] + [name]
                raise ValidationError(
                    "expression: formulas can't read each other in a circle ("
                    + " → ".join(circle)
                    + ")"
                )
            path.append(name)
            for used in reads.get(name, ()):
                if used in reads:
                    visit(used)
            path.pop()

        visit(field_name)

    def _formula_holders(
        self, target_field: FieldDTO
    ) -> list[tuple[FieldDTO, list[str | None]]]:
        """Every formula field that reads `target_field`, with how (`via` as in
        `_template_holders`: None for directly, or the link field it is
        reached through). Resolved by field identity through the inheritance
        chain, so a child's own field shadowing an inherited one is left
        alone."""
        schemas = self._repo.list_all()
        if not any(f.dtype in COMPUTED_DTYPES for s in schemas for f in s.fields):
            return []
        found: list[tuple[FieldDTO, list[str | None]]] = []
        for schema in schemas:
            own = [f for f in schema.fields if f.dtype in COMPUTED_DTYPES]
            if not own:
                continue
            resolved = {rf.field.name: rf.field for rf in self.collect_fields(schema)}
            for f in own:
                try:
                    formula = formulas.parse(
                        (f.restrictions or {}).get("expression", "")
                    )
                except ValidationError:
                    continue
                vias: list[str | None] = []
                for name in formula.names:
                    base, _, sub = name.partition(".")
                    hit = resolved.get(base)
                    if hit is not None and hit.id == target_field.id:
                        if None not in vias:
                            vias.append(None)
                        continue
                    target = (hit.restrictions or {}).get("schema") if hit else None
                    if sub and hit and hit.dtype == "reference" and target:
                        try:
                            through = {
                                rf.field.name: rf.field.id
                                for rf in self.collect_fields(self.get(target))
                            }
                        except NotFoundError:
                            continue
                        if through.get(sub) == target_field.id and base not in vias:
                            vias.append(base)
                if vias:
                    found.append((f, vias))
        return found

    def _rewrite_formulas(
        self,
        holders: list[tuple[FieldDTO, list[str | None]]],
        old: str,
        new: str,
    ) -> None:
        """Rename `old` to `new` in every formula in `holders`: each is an edit
        of that field, logged like any other."""
        for f, vias in holders:
            restrictions = dict(f.restrictions or {})
            expression = restrictions["expression"]
            for via in vias:
                expression = formulas.rename(expression, old, new, via)
            restrictions["expression"] = expression
            changed = self._repo.update_field(f.id, restrictions=restrictions)
            if self._audit:
                self._audit.log_change(
                    "update", "field", f.id, f.to_dict(), changed.to_dict()
                )

    def restore_field_plan(
        self, schema_name: str, field_id: uuid.UUID
    ) -> RestorePlanDTO:
        """What restoring this deleted field would do: bring it back to its
        schema, with the values records still hold for it. Blocked by a deleted
        schema (restore that first) or by a live field that has taken its name."""
        schema, field = self._deleted_field(schema_name, field_id)
        plan = RestorePlanDTO(
            kind="field",
            id=field.id,
            name=field.name,
            records=0,
            schema_name=schema.name,
            deleted_at=field.deleted_at,
        )
        if schema.deleted_at is not None:
            plan.blocked_by = BlockerDTO(kind="schema", id=schema.id, name=schema.name)
        elif field.name in {f.name for f in schema.fields}:
            plan.reason = (
                f"A field named '{field.name}' now exists on '{schema.name}'. "
                "Rename or delete it, then restore this one."
            )
        return plan

    @_one_action
    def restore_field(self, schema_name: str, field_id: uuid.UUID) -> FieldDTO:
        """Undo delete_field(): the field is back on its schema and every record
        shows the value it held for it again (see SchemaRepository.delete_field)."""
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        plan = self.restore_field_plan(schema_name, field_id)
        if message := plan.blocked_message:
            raise ValidationError(message)
        schema, field = self._deleted_field(schema_name, field_id)
        restored = self._repo.restore_field(field.id)
        if self._audit:
            self._audit.log_change(
                "restore", "field", restored.id, field.to_dict(), restored.to_dict()
            )
        return restored

    def _deleted_field(
        self, schema_name: str, field_id: uuid.UUID
    ) -> tuple[SchemaDTO, FieldDTO]:
        schema = self._repo.get_by_name(schema_name, include_deleted=True)
        if schema is None:
            raise NotFoundError(f"Schema '{schema_name}' not found")
        field = next((f for f in schema.deleted_fields if f.id == field_id), None)
        if field is None:
            if any(f.id == field_id for f in schema.fields):
                raise ValidationError("That field is not deleted")
            raise NotFoundError(
                f"No deleted field '{field_id}' on schema '{schema_name}'"
            )
        return schema, field

    def find_fields(self, ids: set[uuid.UUID]) -> dict[uuid.UUID, tuple[FieldDTO, str]]:
        """Fields by id with the name of their schema, deleted ones included;
        ids that are gone are left out."""
        found = self._repo.find_fields(ids)
        names: dict[uuid.UUID, str] = {}
        out: dict[uuid.UUID, tuple[FieldDTO, str]] = {}
        for fid, field in found.items():
            if field.schema_id not in names:
                schema = self._repo.get_by_id(field.schema_id, include_deleted=True)
                names[field.schema_id] = schema.name if schema else ""
            out[fid] = (field, names[field.schema_id])
        return out

    @_one_action
    def delete_field(self, schema_name: str, field_name: str) -> None:
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        # Deleting a field can destroy every value held in it: it takes the
        # right to delete too, not only to change the structure.
        self._permissions.require(permissions.DELETE)
        schema = self.get(schema_name)
        field = next((f for f in schema.fields if f.name == field_name), None)
        if field is None:
            raise NotFoundError(
                f"Field '{field_name}' not found on schema '{schema_name}'"
            )
        users = [f for f, _ in self._formula_holders(field) if f.id != field.id]
        if users:
            raise ValidationError(
                f"'{field_name}' is used by the formula"
                + ("s " if len(users) > 1 else " ")
                + ", ".join(f"'{f.name}'" for f in users)
                + ". Change or delete "
                + ("those" if len(users) > 1 else "that formula")
                + " first."
            )
        holders = self._template_holders(field)
        rule_holders = self._filename_rule_holders(field)
        # A uniqueness policy can't outlive one of its fields.
        kept_keys = [k for k in schema.unique_keys if str(field.id) not in k]
        stamp = datetime.now(timezone.utc)
        if self._audit:
            self._audit.log_change(
                "delete", "field", field.id, field.to_dict(), None, timestamp=stamp
            )
        self._repo.delete_field(field.id, stamp)
        if len(kept_keys) != len(schema.unique_keys):
            updated = self._repo.update(
                schema.id, name=None, description=None, unique_keys=kept_keys
            )
            if self._audit:
                self._audit.log_change(
                    "update", "schema", updated.id, schema.to_dict(), updated.to_dict()
                )
        self._rewrite_templates(
            holders, lambda tpl, via: templating.remove_field(tpl, field_name, via)
        )
        self._rewrite_charts(schema, field_name, None)
        # A field filled from this file's name has nothing to read any more.
        self._rewrite_filename_rules(rule_holders, None)

    @staticmethod
    def check_restrictions(dtype: str, restrictions: dict[str, Any]) -> None:
        """Refuse restrictions a field of `dtype` can't have (unknown keys,
        values of the wrong shape): what `add_field`/`update_field` check
        first, for a caller asking about rules before saving them."""
        _validate_restriction_keys(dtype, restrictions)

    @_one_action
    def update_field(
        self,
        schema_name: str,
        field_name: str,
        *,
        new_name: str | None = None,
        required: bool | None = None,
        restrictions: dict | None = None,
        default_value: Any = ...,
        label: Any = ...,
        description: Any = ...,
        term: Any = ...,
    ) -> FieldDTO:
        """Change a field; `...` (and None for name, required, restrictions)
        leaves that part as it is, None or "" clears a label, description or
        term."""
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        schema = self.get(schema_name)
        field = next((f for f in schema.fields if f.name == field_name), None)
        if field is None:
            raise NotFoundError(
                f"Field '{field_name}' not found on schema '{schema_name}'"
            )
        renaming = bool(new_name and new_name != field_name)
        if renaming:
            assert new_name is not None  # implied by `renaming`
            validate_name(new_name, "field name")
            if any(f.name == new_name for f in schema.fields):
                raise AlreadyExistsError(
                    f"Field '{new_name}' already exists on schema '{schema_name}'"
                )
        _check_computed(
            field.dtype,
            bool(required),
            None if default_value is ... else default_value,
        )
        if restrictions is not None:
            _validate_restriction_keys(field.dtype, restrictions)
            known_fields = self.collect_fields(schema)
            known_field_names = _template_names(known_fields)
            restrictions = dict(restrictions)
            _validate_filename_template(
                restrictions, known_field_names, self._reference_targets(schema)
            )
            _validate_from_filename(field.dtype, restrictions, known_fields)
            if field.dtype in COMPUTED_DTYPES:
                self._validate_formula(schema, field_name, restrictions)
            self.check_unit_lock(field, restrictions)
        old_dict = field.to_dict()
        kwargs: dict[str, Any] = dict(
            name=new_name, required=required, restrictions=restrictions
        )
        if default_value is not ...:
            kwargs["default_value"] = default_value
        if label is not ...:
            kwargs["label"] = label or None
        if description is not ...:
            kwargs["description"] = validate_description(description)
        if term is not ...:
            kwargs["term"] = iris.validate_term(term)
        if renaming:
            assert new_name is not None  # implied by `renaming`
            with self.renaming_field(schema, field_name, new_name):
                updated = self._repo.update_field(field.id, **kwargs)
        else:
            updated = self._repo.update_field(field.id, **kwargs)
        if self._audit:
            self._audit.log_change(
                "update", "field", updated.id, old_dict, updated.to_dict()
            )
        return updated

    @contextmanager
    def renaming_field(
        self,
        owner: SchemaDTO,
        old: str,
        new: str,
        among: set[tuple[str, uuid.UUID]] | None = None,
    ) -> Iterator[None]:
        """Around renaming the field `old` of `owner`: everything that names it
        (a template, a filename rule, a formula, a chart) says `new` after.
        Who names it is read before, while its name still says so. `among`:
        only these things (kind, id) may be rewritten."""

        def may(kind: str, thing: SchemaDTO | FieldDTO) -> bool:
            return among is None or (kind, thing.id) in among

        field = next(f for f in owner.fields if f.name == old)
        templates = [
            (
                s,
                vias if may("schema", s) else [],
                [r for r in rows if may("field", r[0])],
            )
            for s, vias, rows in self._template_holders(field)
        ]
        rules = [f for f in self._filename_rule_holders(field) if may("field", f)]
        computed = [r for r in self._formula_holders(field) if may("field", r[0])]
        yield
        self._rewrite_templates(
            templates,
            lambda tpl, via: templating.rename_field(tpl, old, new, via),
        )
        self._rewrite_filename_rules(rules, new)
        self._rewrite_formulas(computed, old, new)
        self._rewrite_charts(owner, old, new, may)

    @staticmethod
    def check_state(kind: str, state: dict[str, Any]) -> None:
        """A kind of record's or a field's state as a device pushed it, checked
        by the validators an edit here meets (the same ones, not copies): its
        description, its term and a field's unit and UCUM code. A device runs
        them too, so a state that fails was made around them."""
        validate_description(state.get("description"))
        iris.validate_term(state.get("term"))
        if kind == "field":
            units.normalise(dict(state.get("restrictions") or {}))

    def check_unit_lock(
        self, field: FieldDTO, restrictions: dict[str, Any] | None
    ) -> None:
        """The unit lock, enforced here for every path that changes a field
        (an edit, a design change, and the authority judging a device's
        push): `field` (as it is now) can't take `restrictions` if that
        changes its unit (`units.unit_changes`) while a record of its kind or
        a kind below holds a value for it (a deleted one too: it can be
        restored, its values with it; a purged one is gone). Nothing stored is ever
        converted, so the values would silently change meaning. A formula
        stores nothing."""
        if field.dtype in COMPUTED_DTYPES:
            return
        if not units.unit_changes(field.restrictions, restrictions):
            return
        if self._records is None:
            return
        # Its kind and every kind below, deleted ones too (restored, they
        # bring their records back).
        every = [*self._repo.list_all(), *self._repo.list_deleted()]
        below, frontier = {field.schema_id}, [field.schema_id]
        while frontier:
            parent = frontier.pop()
            for s in every:
                if s.parent_id == parent and s.id not in below:
                    below.add(s.id)
                    frontier.append(s.id)
        if self._records.field_holds_values(field.id, sorted(below, key=str)):
            raise ValidationError(units.locked_message(field.display_name))

    @_one_action
    def reorder_fields(
        self, schema_name: str, field_ids: list[uuid.UUID]
    ) -> list[FieldDTO]:
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        schema = self.get(schema_name)
        own_field_ids = {f.id for f in schema.fields}
        invalid = [fid for fid in field_ids if fid not in own_field_ids]
        if invalid:
            raise ValidationError(
                f"Field IDs not found on schema '{schema_name}': "
                + ", ".join(str(i) for i in invalid)
            )
        before = {f.id: f for f in schema.fields}
        ordered = self._repo.reorder_fields(schema.id, field_ids)
        if self._audit:
            # A field's place is part of the field, so each one that moved is an
            # edit of it.
            for field in ordered:
                old = before.get(field.id)
                if old is not None and old.position != field.position:
                    self._audit.log_change(
                        "update", "field", field.id, old.to_dict(), field.to_dict()
                    )
        return ordered

    def _children_by_parent(self) -> dict[uuid.UUID, list[SchemaDTO]]:
        by_parent: dict[uuid.UUID, list[SchemaDTO]] = {}
        for s in self._repo.list_all():
            if s.parent_id:
                by_parent.setdefault(s.parent_id, []).append(s)
        return by_parent

    def get_by_id(
        self, schema_id: uuid.UUID, include_deleted: bool = False
    ) -> SchemaDTO | None:
        return self._repo.get_by_id(schema_id, include_deleted=include_deleted)

    def ancestors(self, schema: SchemaDTO) -> list[SchemaDTO]:
        """Parent, grandparent, ... -- nearest first. A soft-deleted ancestor
        still counts (see collect_fields): records keep pointing at it."""
        chain: list[SchemaDTO] = []
        current = schema
        while current.parent_id:
            parent = self._repo.get_by_id(current.parent_id, include_deleted=True)
            if parent is None:
                break
            chain.append(parent)
            current = parent
        return chain

    def descendants(self, schema: SchemaDTO) -> list[tuple[SchemaDTO, int]]:
        """Every schema that (transitively) inherits from `schema`, with its
        depth below it (children are 1), parents before their children."""
        by_parent = self._children_by_parent()
        found: list[tuple[SchemaDTO, int]] = []
        frontier = [(schema.id, 0)]
        while frontier:
            parent_id, depth = frontier.pop(0)
            for child in by_parent.get(parent_id, []):
                found.append((child, depth + 1))
                frontier.append((child.id, depth + 1))
        return found

    def _descendant_count(
        self, schema_id: uuid.UUID, children_by_parent: dict[uuid.UUID, list[SchemaDTO]]
    ) -> int:
        """How many schemas (transitively) inherit from schema_id. Purely
        informational for get_delete_impact() -- delete() does not touch
        them, see SchemaRepository.delete() -- but it's what blocks purge()
        until they're gone or repointed."""
        children = children_by_parent.get(schema_id, [])
        return len(children) + sum(
            self._descendant_count(c.id, children_by_parent) for c in children
        )

    def get_delete_impact(self, name: str) -> SchemaDeleteImpactDTO:
        """What deleting this schema would take with it: every record it
        types itself, across every collection -- the same set delete()
        actually moves to Recently Deleted, computed up front so the UI can
        warn before the delete happens. child_schema_count is informational
        only -- see _descendant_count."""
        schema = self.get(name)
        record_count = (
            self._records.count_by_schema_ids([schema.id])
            if self._records is not None
            else 0
        )
        return SchemaDeleteImpactDTO(
            child_schema_count=self._descendant_count(
                schema.id, self._children_by_parent()
            ),
            record_count=record_count,
        )

    def delete(self, name: str, progress: Progress | None = None) -> None:
        """Soft-delete: the schema (and every record typed by it, across
        every collection — see SchemaRepository.delete) moves to Recently
        Deleted, reversible via restore() within the retention window.
        Schemas that inherit from this one are left untouched and keep
        resolving its fields; see docs/guides/deleting-and-restoring.md."""
        self._permissions.require(permissions.DELETE)
        self._whole_project()
        schema = self.get(name)
        stamp = datetime.now(
            timezone.utc
        )  # the entry's time and the stamp: one instant
        before = self._cascade_before(schema.id)
        with self._one_event("delete", before, None):
            if self._audit:
                self._audit.log_change(
                    "delete",
                    "schema",
                    schema.id,
                    schema.to_dict(),
                    None,
                    timestamp=stamp,
                )
            self._repo.delete(schema.id, stamp)
            self._log_cascade(schema.id, before, progress, "Deleting records")

    def _cascade_before(self, schema_id: uuid.UUID) -> States:
        return (
            record_states(self._records, schema_id=schema_id) if self._records else {}
        )

    def _log_cascade(
        self,
        schema_id: uuid.UUID,
        before: States,
        progress: Progress | None = None,
        label: str = "Recording changes",
    ) -> None:
        """An entry for each of the schema's records its delete or restore
        changed (`services/cascades`)."""
        if self._records:
            log_cascade(
                self._records,
                self._audit,
                before,
                schema_id=schema_id,
                progress=progress,
                label=label,
            )

    def _one_event(self, kind: str, before: States, stamp: datetime | None):
        """One action, shown as one event: a schema's delete or restore and
        what it does to its records."""
        if not self._audit:
            return nullcontext()
        # Shown as one event only when it takes records with it.
        many = any(
            (at is None) if kind == "delete" else (stamp is not None and at == stamp)
            for at in before.values()
        )
        return _both(
            self._audit.operation(),
            self._audit.batch(kind) if many else nullcontext(),
        )

    def list_deleted(self) -> list[SchemaDTO]:
        return self._repo.list_deleted()

    def find(self, ids: set[uuid.UUID]) -> dict[uuid.UUID, SchemaDTO]:
        """Schemas by id, deleted ones included; ids that are gone are left out."""
        found: dict[uuid.UUID, SchemaDTO] = {}
        for schema_id in ids:
            dto = self._repo.get_by_id(schema_id, include_deleted=True)
            if dto:
                found[schema_id] = dto
        return found

    def id_of(self, name: str) -> uuid.UUID:
        """A schema's id by name, deleted or not (its history outlives it)."""
        schema = self._repo.get_by_name(name, include_deleted=True)
        if schema is None:
            raise NotFoundError(f"Schema '{name}' not found")
        return schema.id

    def _by_name_or_id(self, ref: str) -> SchemaDTO | None:
        """A schema, deleted or not, by name or (as the schema page's address
        has it) by id."""
        schema = self._repo.get_by_name(ref, include_deleted=True)
        if schema is None:
            try:
                schema = self._repo.get_by_id(uuid.UUID(ref), include_deleted=True)
            except ValueError:
                pass
        return schema

    def restore_plan(self, name: str) -> RestorePlanDTO:
        """What restoring this deleted schema would bring back: it and the
        records deleted with it, not those deleted on their own earlier."""
        schema = self._by_name_or_id(name)
        if schema is None:
            raise NotFoundError(f"Schema '{name}' not found")
        if schema.deleted_at is None:
            raise ValidationError(f"Schema '{name}' is not deleted")
        return RestorePlanDTO(
            kind="schema",
            id=schema.id,
            name=schema.name,
            records=self._repo.cascade_count(schema.id),
            deleted_at=schema.deleted_at,
        )

    def restore(self, name: str, progress: Progress | None = None) -> SchemaDTO:
        """Undo delete(): the schema and the records cascade-deleted with it
        become live again (see SchemaRepository.restore)."""
        self._permissions.require(permissions.CHANGE_STRUCTURE)
        self._whole_project()
        schema = self._by_name_or_id(name)
        if schema is None:
            raise NotFoundError(f"Schema '{name}' not found")
        if schema.deleted_at is None:
            raise ValidationError(f"Schema '{name}' is not deleted")
        before = self._cascade_before(schema.id)
        with self._one_event("restore", before, schema.deleted_at):
            restored = self._repo.restore(schema.id)
            if self._audit:
                self._audit.log_change(
                    "restore",
                    "schema",
                    restored.id,
                    schema.to_dict(),
                    restored.to_dict(),
                )
            self._log_cascade(schema.id, before, progress, "Restoring records")
        return restored

    def purge(self, name: str) -> None:
        """Permanently remove a schema that's already in Recently Deleted —
        a separate, explicit action from delete(). Irreversible."""
        self._permissions.require(permissions.DELETE)
        self._whole_project()
        schema = self._repo.get_by_name(name, include_deleted=True)
        if schema is None:
            raise NotFoundError(f"Schema '{name}' not found")
        if schema.deleted_at is None:
            raise ValidationError(
                f"Schema '{name}' must be deleted before it can be purged"
            )
        children = [s.name for s in self._repo.list_all() if s.parent_id == schema.id]
        if children:
            raise ValidationError(
                f"Cannot purge '{name}': schema(s) {children} still inherit from it. "
                "Delete or repoint them first."
            )
        if self._audit:
            # Its records go with it, and so does their history.
            self._audit.forget_records_in(schema_id=schema.id)
            self._audit.log_change("purge", "schema", schema.id, schema.to_dict(), None)
        self._repo.purge(schema.id)

    def resolve(self, schema: SchemaDTO) -> ResolvedSchema:
        """`schema` with inherited fields flattened and indexed -- one parent
        walk, however many lookups the caller then makes against it."""
        fields, deleted = self._collect(schema)
        return ResolvedSchema(
            schema=schema,
            fields=fields,
            by_name={rf.field.name: rf.field for rf in fields},
            name_to_id={rf.field.name: str(rf.field.id) for rf in fields},
            id_to_name={str(rf.field.id): rf.field.name for rf in fields},
            deleted_by_id=deleted,
        )

    def resolver(self) -> SchemaResolver:
        """A resolver by schema id for one operation: a page of records, a
        batch import. See `SchemaResolver`."""
        return SchemaResolver(self)

    def name_to_id_map(self, schema: SchemaDTO) -> dict[str, str]:
        """field name → str(field.id), including inherited fields."""
        return {rf.field.name: str(rf.field.id) for rf in self.collect_fields(schema)}

    def id_to_name_map(self, schema: SchemaDTO) -> dict[str, str]:
        """str(field.id) → field name, including inherited fields."""
        return {str(rf.field.id): rf.field.name for rf in self.collect_fields(schema)}

    def lint_names(self) -> list[NameIssue]:
        """Every schema and field whose name isn't a valid slug.

        Slug validation is write-time only, so anything created before it
        existed keeps working; this is how a user finds those rows rather
        than discovering them when a workflow reference reads badly.
        """
        issues: list[NameIssue] = []
        for schema in self._repo.list_all():
            if not is_slug(schema.name):
                issues.append(
                    NameIssue(
                        kind="schema",
                        schema_name=schema.name,
                        name=schema.name,
                        suggestion=_suggest(schema.name),
                    )
                )
            for f in schema.fields:
                if not is_slug(f.name):
                    issues.append(
                        NameIssue(
                            kind="field",
                            schema_name=schema.name,
                            name=f.name,
                            suggestion=_suggest(f.name),
                        )
                    )
        return issues

    def collect_fields(self, schema: SchemaDTO) -> list[ResolvedField]:
        """
        Return all fields for a schema, including inherited ones.
        Own fields come first; parent fields follow (depth-first).
        Own fields shadow parent fields with the same name.
        """
        return self._collect(schema)[0]

    def _collect(
        self, schema: SchemaDTO
    ) -> tuple[list[ResolvedField], dict[str, DeletedField]]:
        """`collect_fields`, and in the same walk up the parent chain the fields
        deleted from `schema` or a schema it inherits from, by id."""
        own = [
            ResolvedField(field=f, source_schema_name=schema.name)
            for f in schema.fields
        ]
        seen_names = {f.field.name for f in own}
        deleted = {
            str(f.id): DeletedField(f, schema.name) for f in schema.deleted_fields
        }

        inherited: list[ResolvedField] = []
        if schema.parent_id:
            # include_deleted: a soft-deleted parent schema must keep
            # resolving here, or a live child schema would silently lose its
            # inherited fields the moment its parent is trashed (restorable,
            # not gone, until purged).
            parent = self._repo.get_by_id(schema.parent_id, include_deleted=True)
            if parent:
                parent_fields, parent_deleted = self._collect(parent)
                deleted = {**parent_deleted, **deleted}
                for resolved in parent_fields:
                    if resolved.field.name not in seen_names:
                        inherited.append(resolved)
                        seen_names.add(resolved.field.name)

        return own + inherited, deleted
