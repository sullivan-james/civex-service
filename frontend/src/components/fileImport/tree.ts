import type {
  Choice,
  FolderGroup,
  FolderItem,
  Look,
  Tree,
  TreeRow,
} from '../../api/fileImports'
import type { Field, Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import { lineage, toKey, type Plan } from './plan'

/** Saying what folders are: the choices a menu offers for a name, and the tree
 * (`FileImportSpec.tree`) with one made. What the choices come to is the
 * server's answer (`Look`), never worked out here. */

export const FOLDER: Choice = { goes: 'folder' }
export const SKIP: Choice = { goes: 'skip' }

export const idOf = (c: Choice) => `${c.kind}.${c.field}`
/** What tells one choice of a menu from another. */
export const valueOf = (c: Choice | null | undefined) =>
  !c
    ? ''
    : c.goes === 'field' || c.goes === 'file'
      ? `${c.goes} ${idOf(c)}`
      : c.goes

/** What decides what is inside (as the server's `Row.choice`). */
export function choiceOf(row: TreeRow | undefined): Choice | undefined {
  const said = (row?.parts ?? []).filter((p) => p !== null)
  return said.filter((p) => p.names).pop() ?? said[0]
}

const sameRow = (a: TreeRow, b: Omit<TreeRow, 'parts'>) =>
  a.how === b.how &&
  a.file === b.file &&
  a.match === b.match &&
  (a.inside ?? '') === (b.inside ?? '')

export const rowFor = (
  tree: Tree,
  group: string,
  row: Omit<TreeRow, 'parts'>,
) => tree[group]?.find((r) => sameRow(r, row))

const insideOf = (group: string, c: Choice | undefined) =>
  c?.goes === 'field' ? idOf(c) : c?.goes === 'folder' ? `${group}/in` : null

/** The tree with a row said (or `at`, its place, changed); no parts: nothing is
 * said of it any more. What was said about the folders inside stays said when
 * only what they are in changes. */
export function say(
  tree: Tree,
  group: string,
  row: TreeRow,
  at = (tree[group] ?? []).findIndex((r) => sameRow(r, row)),
): Tree {
  const rows = [...(tree[group] ?? [])]
  const was = insideOf(group, choiceOf(rows[at]))
  const now = insideOf(group, choiceOf(row))
  if (!row.parts.length && row.how !== 'pattern') {
    if (at >= 0) rows.splice(at, 1)
  } else if (at >= 0) rows[at] = row
  else rows.push(row)
  const next = { ...tree, [group]: rows }
  if (was === null || now === null || was === now || tree[now]?.length)
    return next
  for (const [key, inside] of Object.entries(tree))
    if (key === was || key.startsWith(`${was}/`))
      next[now + key.slice(was.length)] = inside
  return next
}

/** A pattern that takes all these names by what they begin or end with alike;
 * '' when that is nothing. */
export function patternFor(names: string[]): string {
  const [first = '', ...rest] = names
  if (!rest.length) return first
  const alike = (at: (name: string, i: number) => string | undefined) => {
    let n = 0
    while (
      n < Math.min(...names.map((x) => x.length)) &&
      rest.every((x) => at(x, n)?.toLowerCase() === at(first, n)?.toLowerCase())
    )
      n += 1
    return n
  }
  const start = alike((x, i) => x[i])
  const end = Math.min(
    alike((x, i) => x[x.length - 1 - i]),
    Math.min(...names.map((x) => x.length)) - start,
  )
  return start + end
    ? `${first.slice(0, start)}*${end ? first.slice(-end) : ''}`
    : ''
}

/** How many parts a pattern has to say: its braces, or a regular expression's
 * groups; one when it has none. Null: it isn't a pattern. */
export function partsOf(pattern: string): number | null {
  if (!/^\/.+\/$/.test(pattern))
    return Math.max(1, pattern.match(/\{[^{}]*\}/g)?.length ?? 0)
  try {
    const regex = pattern.slice(1, -1).replace(/\(\?P</g, '(?<')
    return Math.max(1, new RegExp(`${regex}|`).exec('')!.length - 1)
  } catch {
    return null
  }
}

const TEXT = ['string', 'longtext']
const READ = ['integer', 'float', 'date', 'datetime']

/** Whether a name can be a field's value. */
function fits(field: Field, item: FolderItem): boolean {
  const { choices, max_length, schema } = field.restrictions
  if (READ.includes(field.type)) return item.reads.includes(field.type)
  if (field.type === 'reference') return typeof schema === 'string'
  if (!TEXT.includes(field.type)) return false
  if (Array.isArray(choices)) return choices.includes(item.name)
  return max_length === undefined || item.name.length <= Number(max_length)
}

/** The types of file a field takes; none: any. */
function onlyOf(field: Field): string[] {
  const { accept } = field.restrictions
  return typeof accept === 'string' && accept
    ? accept.split(',').map((e) => e.trim().toLowerCase())
    : []
}

function takes(field: Field, types: string[]): boolean {
  if (field.type !== 'file' && field.type !== 'file_list') return false
  const only = onlyOf(field)
  return !only.length || types.some((t) => only.includes(t))
}

/** What the import makes, as if it were there: offered again elsewhere. */
export function withMade(schemas: Schema[], tree: Tree): Schema[] {
  const out = schemas.filter((s) => !s.deleted_at).map((s) => ({ ...s }))
  for (const c of Object.values(tree).flatMap((rows) =>
    rows.flatMap((r) => r.parts),
  )) {
    if (!c?.create || !c.kind) continue
    let kind = out.find((s) => s.name === c.kind)
    if (!kind) {
      kind = {
        id: c.kind,
        name: c.kind,
        label: c.kind_label ?? null,
        parent_id: null,
        fields: [],
      } as unknown as Schema
      out.push(kind)
    }
    if (kind.fields.some((f) => f.name === c.field)) continue
    const made = {
      id: idOf(c),
      name: c.field!,
      label: c.label ?? null,
      type: c.goes === 'file' ? 'file' : (c.dtype ?? 'string'),
      required: false,
      restrictions: {},
    } as unknown as Field
    kind.fields = [...kind.fields, made]
  }
  return out
}

/** The kinds a group's folders can be, or be about: not one named above it,
 * and inside those that are. */
export function kindsIn(group: FolderGroup, schemas: Schema[]): Schema[] {
  return schemas.filter((s) => {
    const line = lineage(s.name, schemas)
    return (
      !group.named.includes(s.name) &&
      group.named.every((k) => line.includes(k))
    )
  })
}

/** The files a rule is about, as the menu needs them: by its ending, else any. */
export const filesOf = (row: TreeRow, types: string[]): FolderItem => {
  const ending = /\.[a-z0-9]+$/i.exec(row.match)?.[0].toLowerCase()
  return {
    name: row.match,
    file: true,
    row: null,
    types: ending ? [ending] : types,
    reads: [],
    folders: 0,
    files: 0,
    records: 0,
    over: 0,
    other: 0,
  }
}

export interface Option {
  head: string
  label: string
  choice: Choice
  /** Shown, but these names can't be it. */
  off?: boolean
}

/** Only what makes sense of these names, where they are: a field once, of a
 * type the name reads as, and files only where their type is taken. */
export function optionsFor(
  group: FolderGroup,
  items: FolderItem[],
  schemas: Schema[],
  naming: Look['naming'],
  made: Tree = {},
  /** For the parts of a pattern: a part may be a choice the name isn't. */
  parts = false,
): Option[] {
  const all = withMade(schemas, made)
  const news = new Map(
    Object.values(made)
      .flatMap((rows) => rows.flatMap((r) => r.parts))
      .flatMap((c) => (c?.create ? [[idOf(c), c] as const] : [])),
  )
  const types = [...new Set(items.flatMap((i) => i.types))]
  const loose = items.every((i) => i.file)
  const inside = kindsIn(group, all)
  const taking = (s: Schema) => s.fields.some((f) => takes(f, types))
  // The kinds these files can go in, and those above them.
  const leads = new Set(
    inside.filter(taking).flatMap((s) => lineage(s.name, all)),
  )
  const depth = (s: Schema) => lineage(s.name, all).length
  const kinds = inside
    .filter((s) => !leads.size || leads.has(s.name))
    .sort((a, b) => depth(a) - depth(b))
  const label = (s: Schema) => displayLabel(s.name, s.label)
  const out: Option[] = []
  const files = (of: Schema[], head: string, joined: string) => {
    for (const s of of)
      for (const f of s.fields)
        if (takes(f, types))
          out.push({
            head,
            label: `${label(s)}${joined}${displayLabel(f.name, f.label)}`,
            choice: news.get(`${s.name}.${f.name}`) ?? {
              goes: 'file',
              kind: s.name,
              field: f.name,
              many: f.type === 'file_list',
              only: onlyOf(f),
            },
          })
  }
  if (!loose) {
    const named: Option[] = []
    const details: Option[] = []
    for (const s of kinds)
      for (const f of s.fields) {
        const id = `${s.name}.${f.name}`
        const chosen = Array.isArray(f.restrictions.choices)
        if (group.within.includes(id)) continue
        const off = !items.some((i) => fits(f, i)) && !(chosen && parts)
        if (off && !chosen) continue
        const names = naming[s.name] === f.name
        const choice = news.get(id) ?? {
          goes: 'field' as const,
          kind: s.name,
          field: f.name,
          dtype: READ.includes(f.type) ? f.type : 'string',
          names,
          label: displayLabel(f.name, f.label),
          ref: f.type === 'reference' ? String(f.restrictions.schema) : null,
        }
        ;(names ? named : details).push({
          head: names
            ? 'Each folder is a'
            : 'The name is a detail of what is inside',
          label: `${label(s)}${names ? ', by ' : ': '}${displayLabel(f.name, f.label)}${off ? ' (not one of its choices)' : ''}`,
          choice,
          off,
        })
      }
    out.push(...named, ...details)
  }
  files(
    all.filter((s) => group.named.includes(s.name)).reverse(),
    'The files go in',
    ': ',
  )
  files(kinds, 'Each file is a', ', in ')
  if (!loose)
    out.push({ head: 'Neither', label: 'Just a folder', choice: FOLDER })
  out.push({ head: 'Neither', label: 'Skip', choice: SKIP })
  return out
}

/** A field, or a kind for each file, the import makes. */
export function madeChoice(of: {
  goes: 'field' | 'file'
  kind: string
  name: string
  dtype?: string
}): Choice {
  const label = of.name.trim()
  // No kind: the name is a new kind's, its files in a field "File".
  return of.kind
    ? {
        goes: of.goes,
        kind: of.kind,
        field: toKey(label),
        label,
        dtype: of.dtype ?? 'string',
        create: true,
      }
    : {
        goes: 'file',
        kind: toKey(label),
        field: 'file',
        kind_label: label,
        create: true,
      }
}

/** The fields of a kind its files' own names fill (`from_filename`). */
export const readsItself = (schema: Schema | undefined, tree: Tree): Field[] =>
  (schema?.fields ?? []).filter((f) => {
    const rule = f.restrictions.from_filename as { field?: string } | undefined
    return Object.values(tree).some((rows) =>
      rows.some((r) => {
        const c = choiceOf(r)
        return (
          c?.goes === 'file' &&
          c.kind === schema?.name &&
          rule?.field === c?.field
        )
      }),
    )
  })

/** Required fields of a kind that nothing said so far gives. */
export function notGiven(plan: Plan, schema: Schema): Field[] {
  const said = new Set([
    ...Object.values(plan.tree ?? {}).flatMap((rows) =>
      rows.flatMap((r) =>
        r.parts.flatMap((c) => (c?.kind === schema.name ? [c.field] : [])),
      ),
    ),
    ...(plan.names?.[schema.name] ?? []).map((r) => r.field),
    ...readsItself(schema, plan.tree ?? {}).map((f) => f.name),
    ...Object.keys(plan.given?.[schema.name]?.['']?.values ?? {}),
  ])
  return schema.fields.filter(
    (f) => f.required && f.default == null && !said.has(f.name),
  )
}

/** Names read for a reference that nobody has said the record of. */
export const unmatched = (look: Look) =>
  Object.values(look.links).flatMap((names) =>
    Object.keys(names).filter((n) => names[n] === null),
  )

/** Why the import can't be checked yet; null when it can. */
export function whyNot(plan: Plan, look: Look | undefined): string | null {
  if (!plan.collection) return 'Choose the collection.'
  if (!look?.found.placed) return 'Choose where some files go.'
  return look.unplaced.length ? 'Choose the record the files are in.' : null
}

/** Whether a saved import needs nothing more said about a folder. */
export const saysAll = (plan: Plan, look: Look) =>
  !whyNot(plan, look) && !look.found.open && !unmatched(look).length
