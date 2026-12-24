import type {
  DuplicateCase,
  FieldRule,
  FileImportSpec,
  FileGroup,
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

/** Where files go. */
export interface FileGoes {
  kind: string
  /** Set when the import makes the kind. */
  kindLabel?: string
  field: string
  newField?: boolean
}

/** Everything the person has chosen, before it is an import. */
export interface Plan {
  name: string
  folder: string
  extensions: string[]
  folders: string[]
  collection: string
  /** Texts that set files with one in their path apart. */
  texts: string[]
  /** By `groupKey`; a group not here stays out. */
  files: Record<string, FileGoes>
  /** What the parts of the files' names are, by kind and the part's name. */
  names: Record<string, Record<string, Goes>>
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

export const groupKey = (g: FileGroup) =>
  [g.extension, g.text ? 'text' : 'folder', g.text ?? g.folder ?? ''].join('|')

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

const varies = (part: PathPart) =>
  part.readings.some((r) => r.examples.length > 1)

/** Where files of a type most likely go in a kind: its field for that type of
 * file, else one nothing goes in yet. */
export function likelyField(
  plan: Plan,
  schema: Schema,
  extension: string,
): string | undefined {
  const fields = fileFields(schema)
  const accepts = (name: string) => {
    const accept = schema.fields.find((f) => f.name === name)?.restrictions
      .accept
    return (
      accept !== undefined &&
      JSON.stringify(accept).toLowerCase().includes(extension)
    )
  }
  const taken = Object.values(plan.files)
    .filter((f) => f.kind === schema.name)
    .map((f) => f.field)
  const free = fields.filter((f) => !taken.includes(f))
  return free.find(accepts) ?? free[0] ?? fields[0]
}

/** The plan with some groups of files going somewhere (null: left out), and
 * what their names and the folders above most likely are. Nothing the person
 * chose is changed. */
export function sendFiles(
  plan: Plan,
  groups: FileGroup[],
  goes: FileGoes | null,
  layout: Layout,
  schemas: Schema[],
): Plan {
  const files = { ...plan.files }
  for (const g of groups) {
    if (goes) files[groupKey(g)] = goes
    else delete files[groupKey(g)]
  }
  const next = { ...plan, files }
  if (!goes || goes.kindLabel !== undefined) return next
  const { kind } = goes
  const schema = schemas.find((s) => s.name === kind)
  // What a folder says already isn't read from the name as well.
  const used = new Set(
    [
      ...Object.values(plan.levels),
      ...Object.values(plan.names[kind] ?? {}),
    ].flatMap((g) => (g.kind === kind ? [g.field] : [])),
  )
  const names = { ...plan.names[kind] }
  for (const part of nameParts(next, layout)[kind] ?? []) {
    if (names[part.name]) continue
    const f = likely(part, schema, used)
    if (!f) continue
    used.add(f.name)
    names[part.name] = { kind, field: f.name }
  }
  const levels = { ...plan.levels }
  const depth = Math.max(0, ...groups.map((g) => g.depth))
  let from = 0
  for (const k of lineage(kind, schemas)) {
    if (k === kind && Object.keys(names).length) break
    const at = Object.keys(levels).find((i) => levels[+i].kind === k)
    if (at !== undefined) {
      from = +at + 1
      continue
    }
    const above = schemas.find((s) => s.name === k)
    const fits = [...Array(depth).keys()].slice(from).flatMap((i) => {
      const f = levels[i] ? undefined : likely(layout.folders[i], above, used)
      return f ? [{ i, field: f.name }] : []
    })
    // A folder every file is in tells no records apart: the last resort.
    const best = fits.find((x) => varies(layout.folders[x.i])) ?? fits[0]
    if (!best) continue
    levels[best.i] = { kind: k, field: best.field }
    from = best.i + 1
  }
  return { ...next, levels, names: { ...plan.names, [kind]: names } }
}

/** The groups of file that come in, together when they go to one place. */
export function chosen(plan: Plan, layout: Layout) {
  const out: { goes: FileGoes; groups: FileGroup[] }[] = []
  for (const g of layout.files) {
    const goes = plan.files[groupKey(g)]
    if (!goes) continue
    const same = out.find(
      (o) => o.goes.kind === goes.kind && o.goes.field === goes.field,
    )
    if (same) same.groups.push(g)
    else out.push({ goes, groups: [g] })
  }
  return out
}

/** The parts of several groups' names, those with one name as one. */
function together(groups: FileGroup[]): PathPart[] {
  const out: PathPart[] = []
  for (const part of groups.flatMap((g) => g.parts)) {
    const at = out.findIndex((p) => p.name === part.name)
    if (at < 0) {
      out.push(part)
      continue
    }
    const readings = [...out[at].readings]
    for (const r of part.readings) {
      const i = readings.findIndex((x) => x.rule.dtype === r.rule.dtype)
      if (i < 0) readings.push(r)
      else
        readings[i] = {
          rule: {
            ...readings[i].rule,
            patterns: [
              ...new Set([...readings[i].rule.patterns, ...r.rule.patterns]),
            ],
          },
          examples: [...new Set([...readings[i].examples, ...r.examples])],
        }
    }
    out[at] = { ...part, files: out[at].files + part.files, readings }
  }
  // What only a stray file or two has is not worth a line.
  const all = groups.reduce((n, g) => n + g.samples, 0)
  return out.filter((p) => p.files * 10 >= all)
}

/** What the names of the files going in each kind hold. */
export function nameParts(
  plan: Plan,
  layout: Layout,
): Record<string, PathPart[]> {
  const by: Record<string, FileGroup[]> = {}
  for (const { goes, groups } of chosen(plan, layout))
    (by[goes.kind] ??= []).push(...groups)
  return Object.fromEntries(
    Object.entries(by).map(([kind, groups]) => [kind, together(groups)]),
  )
}

/** Required fields of a kind the files go in that nothing gives. */
export function notGiven(plan: Plan, kind: string, schemas: Schema[]): Field[] {
  const given = new Set(
    [
      ...Object.values(plan.levels),
      ...Object.values(plan.names[kind] ?? {}),
      ...Object.values(plan.files),
    ].flatMap((g) => (g.kind === kind ? [g.field] : [])),
  )
  return (schemas.find((s) => s.name === kind)?.fields ?? []).filter(
    (f) => f.required && f.default == null && !given.has(f.name),
  )
}

const depthOf = (groups: FileGroup[]) => Math.max(...groups.map((g) => g.depth))

/** The kinds above the files' that no folder names: one record is chosen for
 * each, the lowest being enough. */
export function unplaced(
  plan: Plan,
  layout: Layout,
  schemas: Schema[],
): string[] {
  const out = new Set<string>()
  for (const { groups, goes } of chosen(plan, layout)) {
    for (const kind of lineage(goes.kind, schemas).slice(0, -1).reverse()) {
      const named = Object.entries(plan.levels).some(
        ([i, g]) => +i < depthOf(groups) && g.kind === kind,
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
  const sorts: ImportSort[] = chosen(plan, layout).map(({ goes, groups }) => {
    const line = lineage(goes.kind, schemas)
    const rule = (part: PathPart, g: Goes, folder: boolean): FieldRule => ({
      ...reading(part, g, schemas, folder).rule,
      field: g.kind === goes.kind ? g.field : `${g.kind}.${g.field}`,
      label: part.name,
      create: !!g.create,
      where: part.name,
    })
    const names = together(groups).flatMap((part) => {
      const g = plan.names[goes.kind]?.[part.name]
      return g ? [rule(part, g, false)] : []
    })
    const extensions = [...new Set(groups.map((g) => g.extension))]
    // Files of the type in folders not seen yet come too, unless some don't.
    const all = layout.files
      .filter((g) => extensions.includes(g.extension))
      .every((g) => groups.includes(g))
    return {
      kind: goes.kind,
      kind_label: goes.kindLabel ?? null,
      file_field: goes.field,
      create_file_field: !!goes.newField,
      pattern: all ? null : groups.map((g) => g.pattern).join('|'),
      extensions: extensions.filter((e) => e),
      rules: [
        ...layout.folders.slice(0, depthOf(groups)).flatMap((part, i) => {
          const g = plan.levels[i]
          if (!g || !line.includes(g.kind)) return []
          const r = rule(part, g, true)
          // A name is nearer the file than its folder, and wins.
          return names.some((n) => n.field === r.field) ? [] : [r]
        }),
        ...names,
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
  if (!files.length) return 'Choose where the files go.'
  for (const { goes } of files) {
    if (goes.kindLabel !== undefined && !goes.kindLabel.trim())
      return 'Name the new kind.'
    if (!goes.field) return 'Choose the field the files go in.'
  }
  const kinds = kindsOf(plan, schemas)
  if (Object.values(plan.levels).some((g) => !kinds.includes(g.kind)))
    return 'A folder is a kind no files go in or under.'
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
