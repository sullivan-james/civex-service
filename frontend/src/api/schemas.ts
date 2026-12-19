import { api } from './client'
import { progressHeaders } from './fileAccess'
import { auditUrl, type AuditView, type PaginatedAuditLog } from './audit'

export interface Field {
  id: string
  name: string
  /** Human-facing display name; null means "derive one from name". */
  label: string | null
  /** What the field holds, in free text. */
  description?: string | null
  /** The concept it stands for in a shared vocabulary: an absolute IRI. */
  term?: string | null
  type: string
  required: boolean
  restrictions: Record<string, unknown>
  default: unknown | null
  position: number | null
}

/** A chart (civex/domain/charts.py): bars (what the records are grouped by
 * and what each bar shows, as a summary writes them) or a map of a location
 * field. The one definition a kind's charts, the explorer and the Analytics
 * page share. */
export interface Chart {
  id: string
  title?: string | null
  /** How big its card is: the usual size, or large (full width, taller). */
  size?: 'small' | 'large'
  /** A map: the location field (`field`, or `kind.field` for a kind above). */
  map?: string | null
  group_by: string[]
  measures: string[]
  sort?: { column: string; direction: 'asc' | 'desc' } | null
  /** How it is drawn: `chart` (or absent) picks from what it groups by; or
   * bars, a line, a pie or its table of numbers. */
  show?: 'chart' | 'bars' | 'line' | 'pie' | 'table'
  chart_measure?: string | null
}

export interface Schema {
  id: string
  name: string
  /** Human-facing display name; null means "derive one from name". */
  label: string | null
  description: string | null
  /** The concept it stands for in a shared vocabulary: an absolute IRI. */
  term?: string | null
  parent_id: string | null
  /** Template naming this schema's records; null means the first plain value. */
  display_template: string | null
  /** Uniqueness rules: each a list of this schema's own field names whose
   * values no two records may share (within the same parent record, or the
   * same collection for a top-level record). */
  unique_keys?: string[][]
  /** The charts a list of this kind opens with, in order (none: suggested
   * ones are shown). */
  charts?: Chart[]
  fields: Field[]
  /** When this schema was soft-deleted. Null means live. */
  deleted_at: string | null
}

/** One rule a field of some type can carry; see `domain/field_descriptors.py`. */
export interface RestrictionDescriptor {
  key: string
  label: string
  /** Which editor to show (number, bytes, choices, accept, bbox, ...). */
  control: string
  help: string
}

export interface FieldTypeDescriptor {
  type: string
  label: string
  description: string
  stored_as: string
  /** One line shown beside the input on the record page. */
  entry_hint: string
  example: string
  restrictions: RestrictionDescriptor[]
  supports_default: boolean
  /** Whether a text search looks in values of this type. */
  searchable: boolean
  /** What a summary can work out over a field of this type (besides
   * `count`, which counts records). */
  measures: string[]
  /** How a summary groups by it: each `value`, a number by value or in
   * ranges (`bin`), a date by value or a period (`bucket`), a list by `each`
   * item, or not at all (null). */
  grouping: 'value' | 'bin' | 'bucket' | 'each' | null
  /** The periods a `bucket` grouping offers. */
  buckets: string[]
  /** Worked out from other fields when read, never stored (a formula): it
   * can't be typed in, filtered or sorted by. */
  computed?: boolean
}

/** What a formula would give, saving nothing (`POST
 * /schemas/{s}/fields/preview-formula`). */
export interface FormulaPreview {
  value: unknown
  /** Why it can't be worked out for that record. */
  error: string | null
  /** Why the formula can't be saved. */
  problem: string | null
  result: string | null
  record_id: string | null
  record_name: string | null
}

/** A measure a summary can work out. */
export interface SummaryMeasure {
  key: string
  label: string
  help: string
}

/** An entry in the "what kind of data is this?" picker. */
export interface FieldKind {
  key: string
  label: string
  type: string
  description: string
  /** Restriction the editor leads with for this kind. */
  focus: string | null
}

export interface FieldTypes {
  types: FieldTypeDescriptor[]
  kinds: FieldKind[]
  summary_measures: SummaryMeasure[]
}

export interface SchemaDeleteImpact {
  child_schema_count: number
  record_count: number
}

export interface NameIssue {
  kind: 'schema' | 'field'
  schema_name: string
  name: string
  /** Slugified alternative; null if undecidable. */
  suggestion: string | null
}

/** A `from_filename` rule tried on a file name, by the server. */
export interface FromFilenamePreview {
  /** Per pattern: why it can't be used, or null. */
  problems: (string | null)[]
  /** What the name gives; null when nothing matches or a pattern is bad. */
  value: unknown
  /** A pattern matched but what it captured isn't a value of the kind. */
  error: string | null
  /** For each of the `filenames` asked about, in order: what it gives. */
  results?: FromFilenameResult[]
}

export interface FromFilenameResult {
  filename: string
  /** Null when no pattern matches the name. */
  value: unknown
  error: string | null
}

export interface NamePreview {
  /** The rendered text; null when the template renders to nothing. */
  name: string | null
  /** Why the template isn't valid, when it isn't. */
  error: string | null
}

export const schemasApi = {
  list: () => api.get<Schema[]>('/schemas'),
  lint: () => api.get<NameIssue[]>('/schemas/lint'),
  fieldTypes: () => api.get<FieldTypes>('/schemas/field-types'),
  get: (name: string) => api.get<Schema>(`/schemas/${name}`),
  getDeleteImpact: (name: string) =>
    api.get<SchemaDeleteImpact>(`/schemas/${name}/delete-impact`),
  getAudit: (name: string, offset = 0, limit = 50, view?: AuditView) =>
    api.get<PaginatedAuditLog>(
      auditUrl(`/schemas/${name}`, offset, limit, view),
    ),
  previewFromFilename: (body: {
    filename: string
    patterns: string[]
    kind: string
    /** More names to try the patterns on, answered in `results`. */
    filenames?: string[]
  }) => api.post<FromFilenamePreview>('/schemas/from-filename/preview', body),
  previewName: (
    name: string,
    body: {
      template: string
      values: Record<string, unknown>
      kind: 'record' | 'file'
    },
  ) => api.post<NamePreview>(`/schemas/${name}/preview-name`, body),
  previewFormula: (
    name: string,
    body: {
      expression: string
      result?: string | null
      decimals?: number | null
      field?: string | null
      record_id?: string | null
    },
  ) =>
    api.post<FormulaPreview>(
      `/schemas/${encodeURIComponent(name)}/fields/preview-formula`,
      body,
    ),
  create: (body: {
    name: string
    label?: string
    description?: string
    parent?: string
    fields?: {
      name: string
      label?: string
      type: string
      required?: boolean
      restrictions?: Record<string, unknown>
      default?: unknown
    }[]
  }) => api.post<Schema>('/schemas', body),
  update: (
    name: string,
    body: {
      rename?: string
      // '' clears the label; omit the key to leave it unchanged.
      label?: string
      description?: string
      // '' clears the template; omit the key to leave it unchanged.
      display_template?: string
    },
  ) => api.patch<Schema>(`/schemas/${name}`, body),
  setUniqueKeys: (name: string, keys: string[][]) =>
    api.put<Schema>(`/schemas/${name}/unique-keys`, { keys }),
  setCharts: (name: string, charts: Chart[]) =>
    api.put<Schema>(`/schemas/${name}/charts`, { charts }),
  delete: (name: string, progressId?: string) =>
    api.delete<void>(`/schemas/${name}`, progressHeaders(progressId)),
  listDeleted: () => api.get<Schema[]>('/schemas/deleted'),
  restore: (name: string) => api.post<Schema>(`/schemas/${name}/restore`, {}),
  purge: (name: string, progressId?: string) =>
    api.delete<void>(`/schemas/${name}/purge`, progressHeaders(progressId)),
  addField: (
    name: string,
    body: {
      name: string
      label?: string
      description?: string
      term?: string
      type: string
      required?: boolean
      restrictions?: Record<string, unknown>
      default?: unknown
    },
  ) => api.post<Field>(`/schemas/${name}/fields`, body),
  updateField: (
    name: string,
    fieldName: string,
    body: {
      rename?: string
      // '' clears the label; omit the key to leave it unchanged.
      label?: string
      // '' clears either; omit the key to leave it unchanged.
      description?: string
      term?: string
      required?: boolean
      restrictions?: Record<string, unknown> | null
    },
  ) => api.patch<Field>(`/schemas/${name}/fields/${fieldName}`, body),
  /** What a field's rules as they would be make of the values stored: how
   * many records' values they refuse (a rule never re-checks stored values),
   * and how many leave it empty if it were required. Nothing is changed. */
  checkField: (
    name: string,
    fieldName: string,
    body: {
      restrictions?: Record<string, unknown> | null
      required?: boolean
      /** Count the records holding a value for it (deleting the field). */
      deleting?: boolean
    },
  ) =>
    api.post<FieldCheck>(
      `/schemas/${encodeURIComponent(name)}/fields/${encodeURIComponent(fieldName)}/check`,
      body,
    ),
  deleteField: (name: string, fieldName: string) =>
    api.delete<void>(`/schemas/${name}/fields/${fieldName}`),
  reorderFields: (name: string, order: string[]) =>
    api.put<void>(`/schemas/${name}/fields/reorder`, { order }),
}

/** What a field's rules would leave behind (`checkField`). */
export interface FieldCheck {
  schema_name: string
  field: string
  breaks_rule: number
  blank: number
  /** Records holding a value for the field (asked with `deleting`). */
  holding: number
  /** This copy holds only some of the records: the server may find more. */
  partial: boolean
  examples: { record_id: string; record_name: string | null; message: string }[]
}
