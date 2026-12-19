"""What each field type is, and what rules a field of that type can carry.

This is the one place that says which restriction keys exist for a type and
how they should be presented. `schema_service.VALID_RESTRICTION_KEYS` is
derived from it, and it is served to the web UI (`GET /schemas/field-types`)
so the field editor and the record form render from data instead of
branching on type names in four places.

Descriptors only describe. Whether a *value* is acceptable is still decided
by `RecordService._check_restrictions()` (stored values) and
`SchemaService` (the restriction values themselves).

Rules (validation) are deliberately a separate thing from views (how a value
is displayed, e.g. a spectrogram for audio). Views will get their own
descriptors later; nothing here assumes they live in `restrictions`.

`control` names the editor to show for a restriction:

    number, integer      plain numeric input
    bytes                a size, entered as KB / MB / GB, stored as bytes
    choices              an editable list of allowed values
    accept               file-type presets plus extra extensions
    filename_template    a template with insertable field names
    schema               pick another schema
    timezone             pick an IANA zone
    date_bound           year, month or day text (partial dates allowed)
    datetime_bound       a date and time in the field's zone
    unit                 a unit symbol, grouped by what it measures
    unit_code            the unit's UCUM code (only for a unit civex doesn't
                         know)
    precision            year / month / day
    geometry_types       tick the shapes accepted
    bbox                 west, south, east, north in degrees
    from_filename        a file field of the schema and a pattern that reads
                         this field's value out of the file's name
                         (`domain/filename_extract.py`)
    formula              an expression over the record's fields
                         (`domain/formulas.py`), previewed by the server
    formula_result       what kind of value a formula gives
    decimals             0 to 10 decimal places
    toggle               on or off (the key holds `false` when off; absent
                         means on)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RestrictionDescriptor:
    key: str
    label: str
    control: str
    help: str = ""


@dataclass(frozen=True)
class FieldTypeDescriptor:
    type: str
    label: str
    description: str
    #: How the value is held, in a sentence a researcher can follow.
    stored_as: str
    #: One line shown beside the input on the record page.
    entry_hint: str
    example: str
    restrictions: tuple[RestrictionDescriptor, ...] = ()
    #: Whether "default value" makes sense when creating the field.
    supports_default: bool = True
    #: Whether a text search looks in values of this type (a reference holds
    #: another record's id; a yes/no or a geometry holds no text anyone typed).
    searchable: bool = True
    #: What a summary can work out over a field of this type
    #: (`domain/summary.MEASURES`; `count`, the number of records, needs no
    #: field and is always offered).
    measures: tuple[str, ...] = ("filled",)
    #: How a summary groups records by a field of this type: "value" (each
    #: value its own group), "bin" (each value, or ranges of a width),
    #: "bucket" (each value, or a period: `buckets`), "each" (a list: each
    #: item its own group, so a record is in as many groups as it has
    #: items), or None (can't be grouped by).
    grouping: str | None = None
    #: The periods a "bucket" grouping offers, coarsest first.
    buckets: tuple[str, ...] = ()
    #: Worked out when read, never stored (a formula): nothing can be typed
    #: into it, and lists can't be filtered or sorted by it, since the
    #: database holds no value to test.
    computed: bool = False


#: What a summary works out per type (see FieldTypeDescriptor.measures).
_LABELS = ("filled", "distinct")
_TEXTS = ("filled", "distinct", "min", "max")
_NUMBERS = ("filled", "distinct", "min", "max", "mean", "sum")
_PERIODS = ("year", "month", "week", "day")


@dataclass(frozen=True)
class FieldKind:
    """An entry in the 'what kind of data is this?' picker. Several kinds can
    share one storage type (a quantity is a float with a unit)."""

    key: str
    label: str
    type: str
    description: str
    #: Restriction the editor should lead with for this kind, if any.
    focus: str | None = None


_R = RestrictionDescriptor

_MIN_MAX_NUM = (
    _R("min", "Smallest allowed", "number"),
    _R("max", "Largest allowed", "number"),
)

# A text, number or date field filled from a file's name as the record is
# saved: `{"field": <file or file_list field>, "pattern": <pattern>}`.
_FROM_FILENAME = _R(
    "from_filename",
    "Fill from a file's name",
    "from_filename",
    "When the file is attached or replaced, the value is read from its name "
    "as the record is saved, before the field's rules and unique keys are "
    "checked. You can still edit it: what you type stays until the file "
    "changes.",
)

# The unit's code in UCUM, for a unit civex doesn't know (`domain/units.py`:
# the code of one it knows is never stored).
_UNIT_CODE = _R(
    "unit_code",
    "UCUM code",
    "unit_code",
    "The unit's code in UCUM, such as umol/kg, so other tools read it. Units "
    "civex knows have theirs already.",
)

#: The file-field restriction that keeps a field's bytes on devices: `false`
#: means a device never uploads that field's files to the host in sync.
UPLOAD_KEY = "upload_to_host"

_FILE_RULES = (
    _R(
        "accept",
        "File types accepted",
        "accept",
        "Leave empty to accept any file.",
    ),
    _R("max_size", "Largest file", "bytes"),
    _R(
        UPLOAD_KEY,
        "Upload to host",
        "toggle",
        "Off keeps the file on the devices that hold it; the host still "
        "sees the record and the file's details.",
    ),
    _R(
        "filename_template",
        "Download file name",
        "filename_template",
        "The file keeps its own extension. Empty values are left out; with"
        " none left, the file keeps its original name.",
    ),
)

_REFERENCE_RULES = (
    _R(
        "schema",
        "Points at",
        "schema",
        "Records in this field can only be of this type.",
    ),
)

FIELD_TYPES: dict[str, FieldTypeDescriptor] = {
    d.type: d
    for d in (
        FieldTypeDescriptor(
            "string",
            "Text",
            "Free text, or one value from a fixed list.",
            "Text",
            "Type text.",
            "Grey seal",
            (
                _R(
                    "choices",
                    "Allowed values",
                    "choices",
                    "Leave empty to allow any text.",
                ),
                _R("max_length", "Longest allowed", "integer"),
                _FROM_FILENAME,
            ),
            measures=_TEXTS,
            grouping="value",
        ),
        FieldTypeDescriptor(
            "integer",
            "Whole number",
            "Counts and other whole numbers.",
            "Integer",
            "Enter a whole number.",
            "42",
            (*_MIN_MAX_NUM, _FROM_FILENAME),
            measures=_NUMBERS,
            grouping="bin",
        ),
        FieldTypeDescriptor(
            "float",
            "Decimal number",
            "Measurements. Give it a unit and every value is stored in that unit.",
            "Decimal number, in the field's unit when it has one",
            "Enter a number. With a unit set you can also type a value with "
            "another unit, such as 1024 ft, and it is converted.",
            "312.4",
            (
                *_MIN_MAX_NUM,
                _R(
                    "unit",
                    "Unit",
                    "unit",
                    "Every value is stored in this unit. It can't change once "
                    "the field holds a value: add a new field for another unit.",
                ),
                _UNIT_CODE,
                _FROM_FILENAME,
            ),
            measures=_NUMBERS,
            grouping="bin",
        ),
        FieldTypeDescriptor(
            "boolean",
            "Yes / no",
            "True or false.",
            "True or false",
            "Tick for yes.",
            "true",
            searchable=False,
            grouping="value",
        ),
        FieldTypeDescriptor(
            "date",
            "Date",
            "A day, or a month or year when you only know that much.",
            "ISO text at the precision it was written: 2019, 2019-06 or 2019-06-14",
            "Enter a date as YYYY-MM-DD.",
            "2024-03-15",
            (
                _R(
                    "precision",
                    "Least precise value allowed",
                    "precision",
                    "Year accepts a year, a month or a day. Day accepts full dates only.",
                ),
                _R("min", "Earliest", "date_bound"),
                _R("max", "Latest", "date_bound"),
                _FROM_FILENAME,
            ),
            measures=_TEXTS,
            grouping="bucket",
            buckets=_PERIODS,
        ),
        FieldTypeDescriptor(
            "datetime",
            "Date and time",
            "A moment in time. Stored as UTC; read and shown in a time zone.",
            "UTC instant",
            "Enter a date and time.",
            "2024-03-15T09:30",
            (
                _R(
                    "timezone",
                    "Time zone",
                    "timezone",
                    "Values without a UTC offset are read in this zone. Leave unset "
                    "to use the collection's.",
                ),
                _R("min", "Not before", "datetime_bound"),
                _R("max", "Not after", "datetime_bound"),
                _FROM_FILENAME,
            ),
            measures=_TEXTS,
            grouping="bucket",
            buckets=_PERIODS,
        ),
        FieldTypeDescriptor(
            "geo",
            "Location",
            "A point, line or area on the Earth, in latitude and longitude.",
            "GeoJSON geometry (WGS84, longitude first)",
            "Enter latitude, longitude in degrees, for example 56.12, -3.41. "
            "South and west are negative.",
            "56.12, -3.41",
            (
                _R(
                    "geometry_types",
                    "Shapes allowed",
                    "geometry_types",
                    "Leave all unticked to allow any shape.",
                ),
                _R(
                    "bbox",
                    "Restrict to an area",
                    "bbox",
                    "Degrees. West greater than east crosses the 180th meridian.",
                ),
            ),
            supports_default=False,
            searchable=False,
        ),
        FieldTypeDescriptor(
            "file",
            "File",
            "One file: an image, recording, track, table or anything else.",
            "A reference to the file's contents",
            "Attach a file.",
            "recording.wav",
            _FILE_RULES,
            supports_default=False,
        ),
        FieldTypeDescriptor(
            "file_list",
            "Files",
            "Several files in one field.",
            "A list of file references",
            "Attach one or more files.",
            "photo_1.jpg, photo_2.jpg",
            _FILE_RULES,
            supports_default=False,
        ),
        FieldTypeDescriptor(
            "reference",
            "Link to a record",
            "Points at one record of another type.",
            "The linked record's ID",
            "Search for the record to link.",
            "Deployment GS-2026-014",
            _REFERENCE_RULES,
            supports_default=False,
            searchable=False,
            measures=_LABELS,
            grouping="value",
        ),
        FieldTypeDescriptor(
            "reference_list",
            "Links to records",
            "Points at several records of another type.",
            "A list of record IDs",
            "Search for the records to link.",
            "Two deployments",
            _REFERENCE_RULES,
            supports_default=False,
            searchable=False,
            grouping="each",
        ),
        FieldTypeDescriptor(
            "url",
            "Web address",
            "A link starting with http:// or https://.",
            "Text",
            "Enter a web address.",
            "https://example.org/data",
            measures=_LABELS,
            grouping="value",
        ),
        FieldTypeDescriptor(
            "longtext",
            "Text box",
            "Several lines of free text, such as notes or a description.",
            "Text",
            "Type text. Press Enter for a new line.",
            "Observed two seals hauled out.\nWeather: overcast.",
            (_R("max_length", "Longest allowed", "integer"),),
            supports_default=False,
        ),
        FieldTypeDescriptor(
            "formula",
            "Formula",
            "Worked out from the record's other fields each time it is read, "
            "such as a duration, a ratio or a label made of two codes.",
            "Not stored: worked out from the other fields whenever it is read",
            "Worked out from other fields; it can't be typed in.",
            "mass / height ** 2",
            (
                _R(
                    "expression",
                    "Formula",
                    "formula",
                    'Field names, numbers, "text", + - * / // % **, '
                    "comparisons, and/or/not, a if condition else b, and "
                    "functions such as round(x, 2), days_between(start, end) "
                    'and concat(a, "-", b). A blank value gives a blank '
                    "result unless coalesce(value, fallback) supplies one.",
                ),
                _R(
                    "result",
                    "Gives",
                    "formula_result",
                    "Worked out from the formula when left empty.",
                ),
                _R(
                    "unit",
                    "Unit",
                    "unit",
                    "For a decimal result: the unit the formula gives its value in.",
                ),
                _UNIT_CODE,
                _R("decimals", "Decimal places", "decimals"),
            ),
            supports_default=False,
            searchable=False,
            measures=(),
            computed=True,
        ),
        FieldTypeDescriptor(
            "tags",
            "Tags",
            "A list of short labels.",
            "A list of text values",
            "Enter tags separated by commas.",
            "seal, tagged",
            supports_default=False,
            grouping="each",
        ),
    )
}

#: The kind picker. Order is the order shown.
FIELD_KINDS: tuple[FieldKind, ...] = (
    FieldKind("text", "Text", "string", "Free text."),
    FieldKind(
        "choice",
        "Choice",
        "string",
        "One value from a list you define.",
        focus="choices",
    ),
    FieldKind("integer", "Whole number", "integer", "Counts."),
    FieldKind("number", "Number", "float", "A plain decimal number."),
    FieldKind(
        "quantity",
        "Quantity",
        "float",
        "A measurement with a unit, such as depth in metres.",
        focus="unit",
    ),
    FieldKind("yes_no", "Yes / no", "boolean", "True or false."),
    FieldKind(
        "date",
        "Date",
        "date",
        "A day, or just a month or year.",
        focus="precision",
    ),
    FieldKind("datetime", "Date and time", "datetime", "A moment, with a time zone."),
    FieldKind(
        "location",
        "Location",
        "geo",
        "A point, line or area. Latitude and longitude.",
        focus="geometry_types",
    ),
    FieldKind(
        "file",
        "File",
        "file",
        "An image, recording, track or any other file.",
        focus="accept",
    ),
    FieldKind(
        "files",
        "Files",
        "file_list",
        "Several files.",
        focus="accept",
    ),
    FieldKind(
        "link",
        "Link to a record",
        "reference",
        "Points at a record of another type.",
        focus="schema",
    ),
    FieldKind(
        "links",
        "Links to records",
        "reference_list",
        "Points at several records.",
        focus="schema",
    ),
    FieldKind("textbox", "Text box", "longtext", "Several lines of text."),
    FieldKind("tags", "Tags", "tags", "A list of short labels."),
    FieldKind("url", "Web address", "url", "A link."),
    FieldKind(
        "formula",
        "Formula",
        "formula",
        "Worked out from other fields, such as days_between(start, end).",
        focus="expression",
    ),
)

#: Types worked out when read, never stored (see `FieldTypeDescriptor.computed`).
COMPUTED_DTYPES = frozenset(t for t, d in FIELD_TYPES.items() if d.computed)


def restriction_keys() -> dict[str, frozenset[str]]:
    """Valid restriction keys per type: what the service accepts on save."""
    return {t: frozenset(r.key for r in d.restrictions) for t, d in FIELD_TYPES.items()}


__all__ = [
    "COMPUTED_DTYPES",
    "FIELD_KINDS",
    "FIELD_TYPES",
    "FieldKind",
    "FieldTypeDescriptor",
    "RestrictionDescriptor",
    "restriction_keys",
]
