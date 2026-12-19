# Data model

Fields, records, names, restrictions and formulas: how data is stored, validated and changed.

Moved verbatim from CLAUDE.md; the rules an agent needs before touching any file stay there.

### Data model

- Record `data` is a JSON/JSONB dict keyed by **field UUID**, translated to names at the service boundary (`RecordService._names_to_ids()`/`_ids_to_names()`). Everything above the service sees name-keyed data. Audit snapshots are also id-keyed.
- Field types: `VALID_DTYPES` in `schema_service.py` is the authority. A `formula` stores nothing (see **Formula fields**).
- `file`/`file_list`: `FileRef` dict(s) `{sha256, filename, size, volume, media_type}`; `media_type` is judged from the name when stored (`file_refs.media_type_of`, Python's own table) and left out of a release's record hash; bytes stored by content (`<sha[:2]>/<sha[2:]>`).
- `date`: ISO string at the precision written (`2019`, `2019-06`, `2019-06-14`); `domain/partial_dates.py`, mirrored by `frontend/src/utils/partialDates.ts`.
- `datetime`: always a UTC ISO string. `RecordService.add`/`update` normalise via `_normalise_datetimes()`, reading an offset-less value as wall time in the field's `timezone` restriction, else the collection's, else UTC; DST gaps/overlaps are rejected; `update` skips echoed-back values. Logic in `domain/timezones.py`, mirrored by `frontend/src/utils/dates.ts`, which works to the second: datetime inputs need `step={1}`.
- `geo`: GeoJSON geometry (WGS84, `[lon, lat]`), validated by `domain/geo.py` on every write; text forms via `geo.parse_text`/`geo.to_text`. Mirrored by `frontend/src/utils/geo.ts`; both are tested against the same table of examples.
- `float` with `unit`: one unit per field, every stored value in it. The service never converts; `domain/units.py` (mirrored by `frontend/src/utils/units.ts`) converts only at entry edges. Each table unit has its UCUM code (`units.UCUM`, never stored); a plain label may carry `restrictions.unit_code` (checked for form by `domain/ucum.py`); read a field's code only through `units.code_of`. **The unit lock**: a field's unit (its symbol, or a code it has; adding a code to a plain label is allowed) can't change while a live record holds a value for it. The rule is `units.unit_changes`, applied by `SchemaService.check_unit_lock` for an edit (`update_field`), a design change (harmful and not applicable then) and a device's push (the authority judges it against its own values, `ProjectRules.check_field_change`, before writing). Tests: `tests/services/test_unit_lock.py`, `tests/sync/test_unit_lock_push.py`.
- `reference`: the UUID of another record; target schema via the `schema` restriction.
- Schema inheritance: `SchemaService.collect_fields()` resolves it; parent fields follow own fields.
- **Python ↔ TypeScript mirrors** (`partial_dates`, `timezones`/`dates`, `geo`, `units`, `naming`) must change together.

**Text search matches values, never the stored JSON.** `RecordService.text_search` is the one rule for which fields are searched and `record_repo.text_match` the one predicate (EXISTS over `json_each`/`jsonb_each`, LIKE wildcards escaped, file names, id prefixes of ≥ 4 hex digits). Never search with `cast(data, String)`: it matches field ids and file hashes.

### Records

- **`RecordService.update` replaces `data` whole.** Code that changes some fields uses `patched_data`/`patch` (built-ins: `WorkflowContext.patch_record`), or it erases the rest.
- `_check_references`: a reference target must be live, in the same collection or a `global` one. A collection holds records of every schema (no per-collection schema list).
- `_check_unique` is the single uniqueness enforcement point (scope: same collection, same parent, live records of exactly that schema; a key with any blank field doesn't constrain). Keys are own field ids (`schemas.unique_keys`), defined only by `SchemaService.set_unique_keys`. Every path that brings records back goes through `_restore_clashes`. Not enforced by the database.
- **Moving records**: `plan_move`/`move` is the one rule. **The database holds a child to its parent's collection** (`fk_records_parent_same_dataset`, deferred to commit).
- **Bulk edit**: `plan_bulk_edit`/`bulk_edit`/`bulk_edit_chunks`; each record takes all changes or none, through the same checks as `update` (`_checked_update`). The plan is worked out over the set (`RecordRepository.field_rows`, one statement) and the checks run once per case (`_edit_case`), not once per record; don't turn it back into a per-record walk.
- **An update checks only the values it changes** (`record_service._changed_values`, the one "unchanged" rule behind restrictions, references and unique keys), and changing a rule never re-checks stored values: a record breaking a tightened rule still takes edits to other fields. Sync's `check_incoming` uses the same rule. The field editor warns instead (`QualityService.check_field`). **Required fields** have one rule too, `RecordService._required_left_empty` (own fields only, blank = None/""/[]/{}): `add` refuses any left empty, an update (`_checked_update`, so patch, bulk edit, workflow saves, imports into existing records, the assistant) only one it empties, so a record that predates the rule stays editable; same `ValidationError` "Missing required fields: x" for both. Undo (`apply_changes`, `check_required=False`) and a record brought in with its id (bundle import) skip it, keeping unique keys; sync flags instead of refusing.
- Fields are deleted softly (`fields.deleted_at`): `SchemaDTO.fields` holds only live ones, records keep their values, and `update` carries them across a save. `_ids_to_names` leaves out deleted fields' values and any key naming no field of the kind (one would make a bundle or release unreadable). Field names are unique among live fields only.
- `_strip_derived_file_keys` (`DERIVED_FILE_KEYS`: `location`, `resolved_filename`) removes response-only keys on write, because the UI echoes values back. `_attach_file_locations` runs in `_attach_reference_labels` (API reads), **never** in `_with_names` (audit snapshots), so a location is never frozen into history.
- **Set-level, not per-record.** Planners and bulk paths look things up together, and tests hold their query count constant whatever the size. Don't add a per-record lookup in a loop.

### Names, labels and templates

- Schemas and fields have a `name` (machine key, slug `^[a-z_][a-z0-9_]*$`, validated on create/rename only) and a `label` (display; `display_label` derives one). The UI calls them **Key** and **Name**; never show "label" as a UI word.
- `domain/templating.py` is the one string builder (`{field}`, `{field:spec}`, `{ref.field}` one hop through a `reference` field). Record names (`display_template`) and file names (`filename_template`) both use it. `SchemaService._rewrite_templates` keeps templates in step when fields are renamed or deleted, and logs each rewrite.
- `GET /files/{sha256}` is content-addressed and record-agnostic; it takes `?filename=`.

### Field restrictions

Declared once in `domain/field_descriptors.py` (`FIELD_TYPES`); `VALID_RESTRICTION_KEYS` derives from it and `GET /schemas/field-types` serves it to the UI. Values are validated only in `_check_restrictions()` (`record_service.py`). Adding a restriction: a descriptor entry, its check in `_check_restrictions()`, and only if no existing control fits, a control in `RestrictionControls.tsx` registered in `controlRegistry.ts`. Display (views) is kept apart from validation: don't put view settings in `restrictions`.

### Formula fields

A `formula` field is **worked out when read, never stored**: nothing in `records.data`, history, sync snapshots or bundle records. `domain/formulas.py` is the language, parsed with Python `ast` against an allow-list (no attributes but one-hop `link.field`, no subscripts, lambdas or dunders; size limits) and never `eval`ed; `compute` returns `(None, why)` rather than raising. `SchemaService._validate_formula` checks names, kinds and cycles; a rename rewrites formulas that read the field, and deleting a field a formula reads is refused. **One place works them out**: `RecordService._formula_results` (batched with `_derived_values`); API reads carry them in `derived`, never `data`, via `_attach_formulas` (inside `_attach_reference_labels`, so never in an audit snapshot). Writes drop formula values; filters, sorts, summaries, unique keys, search and name templates refuse or leave out formulas (SQL can't see them).
