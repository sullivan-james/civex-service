import type {
  FieldRule,
  FileImportSpec,
  Given,
  LevelCheck,
  PathPart,
} from '../../api/fileImports'
import type { Field, Schema } from '../../api/schemas'

/** An import as the person puts it together: what the server is sent. */
export type Plan = FileImportSpec

export const EMPTY: Plan = {
  name: '',
  collection: '',
  kind: '',
  file_field: '',
  rules: [],
  extensions: [],
  folders: [],
  tree: {},
  names: {},
  links: {},
  given: {},
  duplicates: {
    same_file_same_values: 'skip',
    same_file_other_values: 'leave',
    same_values_other_file: 'leave',
  },
  keep: 'copy',
}

/** The fields of a kind that names of folders and files give. */
export const readFor = (plan: Plan, kind: string): string[] => [
  ...Object.values(plan.tree ?? {}).flatMap((rows) =>
    rows.flatMap((r) =>
      r.parts.flatMap((p) =>
        p?.goes === 'field' && p.kind === kind && p.field ? [p.field] : [],
      ),
    ),
  ),
  ...(plan.names?.[kind] ?? []).map((r) => r.field),
]

/** `given`'s key for every record of a kind. */
export const ALL = ''

/** A key from what a person typed: lower case, letters, digits and _. */
export function toKey(text: string): string {
  const key = text
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, '_')
    .replace(/^_+|_+$/g, '')
  return /^[0-9]/.test(key) ? `_${key}` : key
}

/** `kind` and the kinds above it, top first. */
export function lineage(kind: string, schemas: Schema[]): string[] {
  const out: string[] = []
  let at = schemas.find((s) => s.name === kind)
  if (!at) return kind ? [kind] : []
  while (at) {
    out.unshift(at.name)
    const above: string | null = at.parent_id
    at = above ? schemas.find((s) => s.id === above) : undefined
  }
  return out
}

const READS: Record<string, string[]> = {
  date: ['date', 'datetime'],
  datetime: ['datetime', 'date'],
  integer: ['integer'],
  float: ['integer'],
  string: ['string'],
  longtext: ['string'],
}

/** How a part is read for a field of a type; undefined: it can't be. */
export function readingFor(part: PathPart, type: string) {
  return (READS[type] ?? [])
    .map((t) => part.readings.find((r) => r.rule.dtype === t))
    .find((r) => r)
}

/** How a part is read for `field`; undefined, one made for it: a date, a
 * number, else its text. */
export function reading(part: PathPart, field?: Field) {
  const by = (t: string) => part.readings.find((r) => r.rule.dtype === t)
  return (
    (field && readingFor(part, field.type)) ??
    by('datetime') ??
    by('date') ??
    by('integer') ??
    by('string') ??
    part.readings[0]
  )
}

/** `rules` with the one for a part of the files' names (none: ignored). */
export function readPart(
  rules: FieldRule[],
  part: PathPart,
  to: { field: string; is?: Field } | null,
): FieldRule[] {
  const rest = rules.filter((r) => r.where !== part.name)
  if (!to) return rest
  const rule: FieldRule = {
    ...reading(part, to.is).rule,
    field: to.field,
    label: part.name,
    create: !to.is,
    where: part.name,
  }
  return [...rest.filter((r) => r.field !== to.field), rule]
}

/** What a new record of a level still needs. */
export function stillNeeds(level: LevelCheck, key: string, given: Given) {
  const of = given[level.kind] ?? {}
  const have = { ...of[ALL]?.values, ...of[key]?.values }
  const needs = level.records.find((r) => r.key === key)?.needs ?? level.needs
  return needs.filter((n) => have[n] === undefined)
}

/** `given` with values for some of a kind's new records (`[ALL]`: all). */
export function giveValues(
  given: Given,
  kind: string,
  keys: string[],
  values: Record<string, unknown>,
): Given {
  const of = { ...given[kind] }
  // Set for all of them: no single one keeps another value.
  if (keys.includes(ALL))
    for (const [key, g] of Object.entries(of)) {
      const rest = Object.entries(g.values ?? {}).filter(
        ([n]) => !(n in values),
      )
      of[key] = { ...g, values: Object.fromEntries(rest) }
    }
  for (const key of keys)
    of[key] = { ...of[key], values: { ...of[key]?.values, ...values } }
  return { ...given, [kind]: of }
}

/** `given` with the record already there that a folder is (none: a new one). */
export function giveRecord(
  given: Given,
  kind: string,
  key: string,
  id: string | undefined,
): Given {
  const { id: _, ...rest } = given[kind]?.[key] ?? {}
  return {
    ...given,
    [kind]: { ...given[kind], [key]: id ? { ...rest, id } : rest },
  }
}

export function shown(value: unknown): string {
  if (value === null || value === undefined) return ''
  return String(value).replace(/^(\d{4}-\d\d-\d\d)T/, '$1 ')
}

/** A length of time in the unit a person would say it in. */
export function aboutTime(seconds: number): string {
  if (seconds < 90) return `${Math.max(1, Math.round(seconds))} seconds`
  if (seconds < 90 * 60) return `${Math.round(seconds / 60)} minutes`
  if (seconds < 48 * 3600) return `${(seconds / 3600).toFixed(1)} hours`
  return `${(seconds / 86400).toFixed(1)} days`
}
