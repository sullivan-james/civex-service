import type {
  DuplicateCase,
  FieldRule,
  FileImportSpec,
  FileShape,
  Given,
  ImportSort,
  Layout,
  LevelCheck,
  PathPart,
} from '../../api/fileImports'
import type { Field, Schema } from '../../api/schemas'

/** The field a part of the paths goes in. */
export interface Goes {
  kind: string
  field: string
  /** The import makes the field. */
  create?: boolean
}

/** Where one shape of file goes. */
export interface FileGoes {
  kind: string
  /** Set when the import makes the kind. */
  kindLabel: string | null
  field: string
  newField: boolean
  /** By the part's place in the name. */
  parts: Record<number, Goes>
}

/** Everything the person has chosen, before it is an import. */
export interface Plan {
  name: string
  folder: string
  extensions: string[]
  folders: string[]
  collection: string
  /** By `shapeKey`; a shape with no kind stays out. */
  files: Record<string, FileGoes>
  /** By level of folder, the top first. */
  levels: Record<number, Goes>
  given: Given
  duplicates: Record<DuplicateCase, string>
  /** Copied into Civex storage, or left where they are and tracked. */
  keep: 'copy' | 'track'
}

export const DEFAULT_DUPLICATES: Record<DuplicateCase, string> = {
  same_file_same_values: 'skip',
  same_file_other_values: 'leave',
  same_values_other_file: 'leave',
}

/** `given`'s key for every record of a kind. */
export const ALL = ''

export const shapeKey = (s: FileShape) => `${s.depth}|${s.extension}|${s.shape}`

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

/** The kinds the plan's files go in and those above them, top first. */
export function kindsOf(plan: Plan, schemas: Schema[]): string[] {
  const all = Object.values(plan.files)
    .map((f) => lineage(f.kind, schemas))
    .sort((a, b) => b.length - a.length)
  return [...new Set(all.flat())]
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

/** How a part is read for a field made for it: a date, a number in a file's
 * name, else its text. */
function ownReading(part: PathPart, folder: boolean) {
  const by = (t: string) => part.readings.find((r) => r.rule.dtype === t)
  return (
    by('datetime') ??
    by('date') ??
    (folder ? undefined : by('integer')) ??
    by('string') ??
    part.readings[0]
  )
}

export function reading(
  part: PathPart,
  goes: Goes | undefined,
  schemas: Schema[],
  folder: boolean,
) {
  const field = schemas
    .find((s) => s.name === goes?.kind)
    ?.fields.find((f) => f.name === goes?.field)
  return (field && readingFor(part, field.type)) ?? ownReading(part, folder)
}

/** The field of `kind` a part most likely is: one named like it, else a
 * required one that takes what it holds. */
function likely(part: PathPart, schema: Schema | undefined, used: Set<string>) {
  const free = (schema?.fields ?? []).filter(
    (f) => !used.has(f.name) && readingFor(part, f.type),
  )
  const name = toKey(part.name)
  const order = (f: Field) =>
    part.readings.findIndex((r) => r === readingFor(part, f.type))
  return (
    free.find((f) => f.name === name) ??
    free.find((f) => f.name.split('_').some((w) => w.startsWith(name))) ??
    free
      .filter((f) => f.required)
      .sort((a, b) => order(a) - order(b))
      // A folder of dates is not offered as somebody's name.
      .find((f) => !/^date/.test(part.readings[0].rule.dtype) || order(f) === 0)
  )
}

/** The plan with a shape's files going in `kind`, and what its name and the
 * folders above most likely are. Nothing the person chose is changed. */
export function chooseKind(
  plan: Plan,
  shape: FileShape,
  kind: string,
  layout: Layout,
  schemas: Schema[],
): Plan {
  const key = shapeKey(shape)
  const { [key]: _, ...others } = plan.files
  if (!kind) return { ...plan, files: others }
  const schema = schemas.find((s) => s.name === kind)
  const taken = Object.values(others)
    .filter((f) => f.kind === kind)
    .map((f) => f.field)
  const fields = fileFields(schema)
  const accepts = (name: string) => {
    const accept = schema?.fields.find((f) => f.name === name)?.restrictions
      .accept
    return (
      accept !== undefined &&
      JSON.stringify(accept).toLowerCase().includes(shape.extension)
    )
  }
  const free = fields.filter((f) => !taken.includes(f))
  const field = free.find(accepts) ?? free[0] ?? fields[0]
  // What a folder says already isn't read from the name as well.
  const used = new Set(
    Object.values(plan.levels)
      .filter((g) => g.kind === kind)
      .map((g) => g.field),
  )
  const parts: Record<number, Goes> = {}
  shape.parts.forEach((part, i) => {
    const f = likely(part, schema, used)
    if (!f) return
    used.add(f.name)
    parts[i] = { kind, field: f.name }
  })
  const levels = { ...plan.levels }
  const line = lineage(kind, schemas)
  let next = 0
  for (const k of line) {
    if (k === kind && Object.keys(parts).length) break
    const at = Object.keys(levels).find((i) => levels[+i].kind === k)
    if (at !== undefined) {
      next = +at + 1
      continue
    }
    for (let i = next; i < shape.depth; i++) {
      if (levels[i]) continue
      const f = likely(
        layout.folders[i],
        schemas.find((s) => s.name === k),
        used,
      )
      if (!f) continue
      levels[i] = { kind: k, field: f.name }
      next = i + 1
      break
    }
  }
  return {
    ...plan,
    levels,
    files: {
      ...others,
      [key]: {
        kind,
        kindLabel: null,
        field: field ?? 'file',
        newField: !field,
        parts,
      },
    },
  }
}

/** The shapes of file that come in, with where they go. */
export function chosen(plan: Plan, layout: Layout) {
  return layout.files.flatMap((shape) => {
    const goes = plan.files[shapeKey(shape)]
    return goes?.kind ? [{ shape, goes }] : []
  })
}

/** The kinds above the files' that no folder names: one record is chosen for
 * each, the lowest being enough. */
export function unplaced(
  plan: Plan,
  layout: Layout,
  schemas: Schema[],
): string[] {
  const out = new Set<string>()
  for (const { shape, goes } of chosen(plan, layout)) {
    for (const kind of lineage(goes.kind, schemas).slice(0, -1).reverse()) {
      const named = Object.entries(plan.levels).some(
        ([i, g]) => +i < shape.depth && g.kind === kind,
      )
      if (named) continue
      out.add(kind)
      if (plan.given[kind]?.[ALL]?.id) break
    }
  }
  return [...out].reverse()
}

export function buildSpec(
  plan: Plan,
  layout: Layout,
  schemas: Schema[],
): FileImportSpec {
  const sorts: ImportSort[] = chosen(plan, layout).map(({ shape, goes }) => {
    const line = lineage(goes.kind, schemas)
    const rule = (part: PathPart, g: Goes, folder: boolean): FieldRule => ({
      ...reading(part, g, schemas, folder).rule,
      field: g.kind === goes.kind ? g.field : `${g.kind}.${g.field}`,
      label: part.name,
      create: !!g.create,
      where: part.name,
    })
    return {
      kind: goes.kind,
      kind_label: goes.kindLabel,
      file_field: goes.field,
      create_file_field: goes.newField,
      pattern: shape.pattern,
      extensions: shape.extension ? [shape.extension] : [],
      rules: [
        ...layout.folders.slice(0, shape.depth).flatMap((part, i) => {
          const g = plan.levels[i]
          // A name nearer the file wins over its folder.
          const nearer = Object.values(goes.parts).some(
            (p) => p.kind === g?.kind && p.field === g.field,
          )
          return g && !nearer && line.includes(g.kind)
            ? [rule(part, g, true)]
            : []
        }),
        ...shape.parts.flatMap((part, i) =>
          goes.parts[i] ? [rule(part, goes.parts[i], false)] : [],
        ),
      ],
    }
  })
  const [first, ...also] = sorts
  return {
    ...(first ?? { kind: '', file_field: '', rules: [], extensions: [] }),
    also,
    name: plan.name.trim(),
    collection: plan.collection,
    folders: plan.folders,
    given: plan.given,
    duplicates: plan.duplicates,
    keep: plan.keep,
    new_collection: false,
    last_folder: plan.folder,
  }
}

/** Why the plan can't be checked yet, in a few words; null when it can. */
export function whyNot(
  plan: Plan,
  layout: Layout,
  schemas: Schema[],
): string | null {
  if (!plan.collection) return 'Choose the collection.'
  const files = chosen(plan, layout)
  if (!files.length) return 'Choose what the files are.'
  for (const { goes } of files) {
    if (goes.kindLabel !== null && !goes.kindLabel.trim())
      return 'Name the new kind.'
    if (!goes.field) return 'Choose the field the files go in.'
  }
  const spec = buildSpec(plan, layout, schemas)
  for (const sort of [spec, ...(spec.also ?? [])]) {
    const names = sort.rules.map((r) => r.field)
    if (names.some((n) => !n || n.endsWith('.'))) return 'Name the new field.'
    if (new Set([...names, sort.file_field]).size !== names.length + 1)
      return 'Two parts go in the same field.'
  }
  return unplaced(plan, layout, schemas).some((k) => !plan.given[k]?.[ALL]?.id)
    ? 'Choose the record the files are in.'
    : null
}

/** What a new record of a level still needs. */
export function stillNeeds(level: LevelCheck, key: string, given: Given) {
  const of = given[level.kind] ?? {}
  const have = { ...of[ALL]?.values, ...of[key]?.values }
  return level.needs.filter((n) => have[n] === undefined)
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
