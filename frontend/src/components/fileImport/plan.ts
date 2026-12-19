import type {
  DuplicateCase,
  FieldRule,
  FileImportSpec,
  Proposal,
} from '../../api/fileImports'
import type { Schema } from '../../api/schemas'

/** A proposed or saved field as the page shows it: kept or left out. */
export interface RuleRow {
  rule: FieldRule
  keep: boolean
  examples: unknown[]
}

/** Everything the person has chosen, before it is an import. */
export interface Plan {
  name: string
  folder: string
  extensions: string[]
  folders: string[]
  collection: string
  /** The kind's key; `kindLabel` set when it is made by the import. */
  kind: string
  kindLabel: string | null
  fileField: string
  /** The file field is made by the import. */
  newFileField: boolean
  rows: RuleRow[]
  duplicates: Record<DuplicateCase, string>
  /** Copied into Civex storage, or left where they are and tracked. */
  keep: 'copy' | 'track'
}

export const DEFAULT_DUPLICATES: Record<DuplicateCase, string> = {
  same_file_same_values: 'skip',
  same_file_other_values: 'leave',
  same_values_other_file: 'leave',
}

export function rowsFrom(proposal: Proposal | undefined): RuleRow[] {
  return (proposal?.fields ?? []).map((f) => ({
    rule: f.rule,
    keep: true,
    examples: f.examples,
  }))
}

export function rowsFromRules(rules: FieldRule[]): RuleRow[] {
  return rules.map((rule) => ({ rule, keep: true, examples: [] }))
}

/** The file fields of a kind of record. */
export function fileFields(schema: Schema | undefined): string[] {
  return (schema?.fields ?? [])
    .filter((f) => f.type === 'file' || f.type === 'file_list')
    .map((f) => f.name)
}

/** A key from what a person typed: lower case, letters, digits and _. */
export function toKey(text: string): string {
  const key = text
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, '_')
    .replace(/^_+|_+$/g, '')
  return /^[0-9]/.test(key) ? `_${key}` : key
}

export function buildSpec(
  plan: Plan,
  schema: Schema | undefined,
): FileImportSpec {
  const have = new Set((schema?.fields ?? []).map((f) => f.name))
  return {
    name: plan.name.trim(),
    collection: plan.collection,
    kind: plan.kind,
    kind_label: plan.kindLabel,
    file_field: plan.fileField,
    create_file_field: plan.newFileField,
    rules: plan.rows
      .filter((r) => r.keep)
      .map((r) => ({ ...r.rule, create: !have.has(r.rule.field) })),
    extensions: plan.extensions,
    folders: plan.folders,
    duplicates: plan.duplicates,
    keep: plan.keep,
    new_collection: false,
    last_folder: plan.folder,
  }
}

/** Why the plan can't be checked yet, in a few words; null when it can. */
export function whyNot(plan: Plan): string | null {
  if (!plan.collection) return 'Choose the collection.'
  if (!plan.kind) return 'Choose the kind of record.'
  if (!plan.fileField) return 'Choose the field the files go in.'
  const kept = plan.rows.filter((r) => r.keep).map((r) => r.rule.field)
  if (kept.some((f) => !f)) return 'Name every field kept.'
  if (new Set(kept).size !== kept.length)
    return 'Two fields have the same name.'
  if (kept.includes(plan.fileField))
    return `'${plan.fileField}' holds the file; name the other field differently.`
  return null
}

export function shown(value: unknown): string {
  if (value === null || value === undefined) return ''
  return String(value)
}

/** A length of time in the unit a person would say it in. */
export function aboutTime(seconds: number): string {
  if (seconds < 90) return `${Math.max(1, Math.round(seconds))} seconds`
  if (seconds < 90 * 60) return `${Math.round(seconds / 60)} minutes`
  if (seconds < 48 * 3600) return `${(seconds / 3600).toFixed(1)} hours`
  return `${(seconds / 86400).toFixed(1)} days`
}
