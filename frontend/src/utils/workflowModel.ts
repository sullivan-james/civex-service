import type { FilterTreeWire } from './filterTree'
import {
  isMap,
  isSeq,
  parseDocument,
  type Document,
  YAMLMap,
  YAMLSeq,
} from 'yaml'

/**
 * A workflow as the builder edits it, read from and written back into its
 * YAML. The YAML stays the workflow (it is what is saved, shared and run);
 * this is only the part a form shows. Writing changes only the keys the form
 * owns, on the document as it was parsed, so comments, key order and keys the
 * form knows nothing about (a step's `timeout`, an input's `description`)
 * survive a round trip through the builder.
 */

export type PortKind = 'table' | 'files' | 'value'

/** A port a step gives, by its name: a command's `kind`, or the `slot` of a
 * built-in step's own that it is. */
export interface DraftGive {
  kind?: PortKind
  slot?: string
  /** The run keeps it for people to open. */
  keep?: boolean
}

export interface DraftStep {
  id: string
  /** What the step is called on screen (`name:`); `id` stays when it is
   * renamed. */
  name?: string
  /** The step it is (`civex/records`); '' for a command. */
  uses: string
  /** A command's one line, run with bash in the workflow's folder; undefined
   * for a step that `uses` another. */
  run?: string
  config: Record<string, unknown>
  /** The ports it takes: its own name for each -> the port's name. */
  gets: Record<string, string>
  /** The ports it makes, by name. None for a `uses` step: all of the step's
   * own, under their own names. */
  gives: Record<string, DraftGive>
  /** The step's `if:`, or '' for none. */
  condition: string
}

/** Where the commands run (`environment:`): an image, and lines on top. */
export interface DraftEnvironment {
  image: string
  layers: string[]
}

/** What it reaches on the internet (`permissions.network`): `setup` the
 * sites its setup may reach besides package sites (always allowed), `steps`
 * none, any site, or only these sites. */
export interface Network {
  setup: string[]
  steps: 'none' | 'any' | string[]
}

const SITE =
  /^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}(:\d{1,5})?$/

/** A typed site cleaned as civex cleans it (lower case, no `https://` or
 * trailing slash), or null when it isn't a site's name. */
export function cleanSite(typed: string): string | null {
  const site = typed
    .trim()
    .toLowerCase()
    .replace(/^[a-z]+:\/\//, '')
    .replace(/\/+$/, '')
  return SITE.test(site) ? site : null
}

export function noNetwork(): Network {
  return { setup: [], steps: 'none' }
}

/** `network:` as written: the old single words are shorthand. */
function readNetwork(raw: unknown): Network {
  if (raw === 'full') return { setup: [], steps: 'any' }
  if (typeof raw === 'string' || raw == null) return noNetwork()
  const n = plain(raw)
  const steps = n.steps
  return {
    setup: strings(n.setup),
    steps:
      steps === 'any'
        ? 'any'
        : Array.isArray(steps)
          ? strings(steps)
          : typeof steps === 'string' && steps !== 'none'
            ? [steps]
            : 'none',
  }
}

/** `network:` with only what differs from no internet; null for none. */
function networkNode(n: Network): Record<string, unknown> | null {
  const steps =
    Array.isArray(n.steps) && n.steps.length === 0 ? 'none' : n.steps
  const out: Record<string, unknown> = {
    ...(n.setup.length ? { setup: n.setup } : {}),
    ...(steps !== 'none' ? { steps } : {}),
  }
  return Object.keys(out).length ? out : null
}
export type ComputerAccess = 'own_folder' | 'everything'

/** What its runs are allowed (`permissions:`). */
export interface DraftPermissions {
  /** `review`: a run's changes wait for someone to approve them. */
  review: boolean
  network: Network
  secrets: string[]
  computer: ComputerAccess
}

/** `needs.resources`: what each step may use. */
export interface DraftResources {
  cpu?: number
  memory?: string
  scratch?: string
  timeout?: number
}

/** The `schedule` trigger: a clock, in UTC. */
export interface DraftSchedule {
  cron: string
  /** Start it on the records of the workflow's kind (else on none). */
  records: boolean
  /** Only the records matching this (a filter tree). */
  where: FilterTreeWire | null
  /** The most records one tick starts it on; null = civex's default. */
  limit: number | null
}

/** `triggers.workflow_finished`: start it when another workflow finishes. */
export interface DraftAfter {
  workflow: string
  /** `succeeded`: on the records that did not fail; `finished`: either way. */
  when: 'succeeded' | 'finished'
}

export interface DraftInput {
  /** The port steps get it as. */
  key: string
  type: PortKind
  label: string
  /** For a value: what it is when none is given (a number or text, as
   * written); null: none. */
  default?: unknown
}

export interface WorkflowDraft {
  name: string
  description: string
  enabled: boolean
  /** The kind of record its triggers name; '' when none does (it then runs on
   * whatever records it is started with). */
  schema: string
  onCreated: boolean
  onUpdated: boolean
  /** The fields whose change starts it; empty = any field. */
  watchFields: string[]
  schedule: DraftSchedule | null
  after: DraftAfter | null
  /** `triggers.where`: what starts it by itself skips records not matching. */
  onlyWhere: FilterTreeWire | null
  environment: DraftEnvironment | null
  resources: DraftResources
  permissions: DraftPermissions
  inputs: DraftInput[]
  steps: DraftStep[]
}

export function emptyDraft(): WorkflowDraft {
  return {
    name: '',
    description: '',
    enabled: false,
    schema: '',
    onCreated: false,
    onUpdated: false,
    watchFields: [],
    schedule: null,
    after: null,
    onlyWhere: null,
    environment: null,
    resources: {},
    permissions: emptyPermissions(),
    inputs: [],
    steps: [],
  }
}

export function emptyPermissions(): DraftPermissions {
  return {
    review: false,
    network: noNetwork(),
    secrets: [],
    computer: 'own_folder',
  }
}

function plain(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : value == null ? '' : String(value)
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.map(text) : []
}

function readEnvironment(raw: unknown): DraftEnvironment | null {
  if (raw == null) return null
  const e = plain(raw)
  return { image: text(e.image), layers: strings(e.layers) }
}

/** `gets:`, a list of ports or its own name for each. */
function readGets(raw: unknown): Record<string, string> {
  if (Array.isArray(raw)) return Object.fromEntries(raw.map((p) => [p, p]))
  return Object.fromEntries(
    Object.entries(plain(raw)).map(([slot, port]) => [slot, text(port)]),
  )
}

/** `gives:`, with its short forms: a list, or a kind (`run:`) or a slot
 * (`uses:`) for each. */
function readGives(raw: unknown, run: boolean): Record<string, DraftGive> {
  const entries: [string, unknown][] = Array.isArray(raw)
    ? raw.map((p) => [text(p), null])
    : Object.entries(plain(raw))
  return Object.fromEntries(
    entries.map(([name, v]) => [
      name,
      typeof v === 'string'
        ? ((run ? { kind: v } : { slot: v }) as DraftGive)
        : ({ ...plain(v) } as DraftGive),
    ]),
  )
}

function readResources(needs: unknown): DraftResources {
  const r = plain(plain(needs).resources)
  return {
    ...(typeof r.cpu === 'number' ? { cpu: r.cpu } : {}),
    ...(r.memory != null ? { memory: text(r.memory) } : {}),
    ...(r.scratch != null ? { scratch: text(r.scratch) } : {}),
    ...(typeof r.timeout === 'number' ? { timeout: r.timeout } : {}),
  }
}

function readPermissions(raw: unknown): DraftPermissions {
  const p = plain(raw)
  return {
    review: p.review === true,
    network: readNetwork(p.network),
    secrets: strings(p.secrets),
    computer: p.computer === 'everything' ? 'everything' : 'own_folder',
  }
}

export type ReadResult =
  { ok: true; draft: WorkflowDraft } | { ok: false; problem: string }

/** The draft a workflow's YAML describes, or why the builder can't show it
 * (it doesn't parse, or isn't a workflow's shape). */
export function readDraft(content: string): ReadResult {
  const doc = parseDocument(content)
  if (doc.errors.length > 0) {
    return { ok: false, problem: doc.errors[0].message.split('\n')[0] }
  }
  const raw = doc.toJS() as unknown
  if (raw === null || raw === undefined)
    return { ok: true, draft: emptyDraft() }
  if (typeof raw !== 'object' || Array.isArray(raw)) {
    return {
      ok: false,
      problem: 'A workflow is a set of keys (name, steps, …).',
    }
  }
  const wf = raw as Record<string, unknown>
  if (wf.format !== 2) {
    return {
      ok: false,
      problem:
        'This workflow is in the old format: rewrite it for format 2 (`format: 2`).',
    }
  }
  if (wf.steps != null && !Array.isArray(wf.steps)) {
    return { ok: false, problem: '`steps` must be a list.' }
  }
  const triggers = plain(wf.triggers)
  const created = triggers.record_created
    ? plain(triggers.record_created)
    : null
  const updated = triggers.record_updated
    ? plain(triggers.record_updated)
    : null
  const sched = triggers.schedule ? plain(triggers.schedule) : null
  const after = triggers.workflow_finished
    ? plain(triggers.workflow_finished)
    : null
  const steps = ((wf.steps as unknown[]) ?? []).map((s) => {
    const step = plain(s)
    const run = step.run != null
    return {
      id: text(step.id),
      ...(typeof step.name === 'string' && step.name.trim()
        ? { name: step.name }
        : {}),
      uses: text(step.uses),
      ...(run ? { run: text(step.run) } : {}),
      config: { ...plain(step.config) },
      gets: readGets(step.gets),
      gives: readGives(step.gives, run),
      condition: text(step.if),
    }
  })
  const inputs = Object.entries(plain(wf.inputs)).map(([key, v]) => {
    const decl = plain(v)
    return {
      key,
      type: (['value', 'table'].includes(text(decl.type))
        ? decl.type
        : 'files') as PortKind,
      label: text(decl.label),
      default: decl.default ?? null,
    }
  })
  return {
    ok: true,
    draft: {
      name: text(wf.name),
      description: text(wf.description),
      enabled: wf.enabled !== false,
      schema:
        text(created?.schema) || text(updated?.schema) || text(sched?.schema),
      onCreated: created !== null,
      onUpdated: updated !== null,
      watchFields: Array.isArray(updated?.fields)
        ? (updated.fields as unknown[]).map(text)
        : [],
      schedule: sched
        ? {
            cron: text(sched.cron),
            records: sched.schema != null,
            where:
              sched.where && typeof sched.where === 'object'
                ? (sched.where as FilterTreeWire)
                : null,
            limit: typeof sched.limit === 'number' ? sched.limit : null,
          }
        : null,
      after: after
        ? {
            workflow: text(after.workflow),
            when: after.when === 'finished' ? 'finished' : 'succeeded',
          }
        : null,
      onlyWhere:
        triggers.where && typeof triggers.where === 'object'
          ? (triggers.where as FilterTreeWire)
          : null,
      environment: readEnvironment(wf.environment),
      resources: readResources(wf.needs),
      permissions: readPermissions(wf.permissions),
      inputs,
      steps,
    },
  }
}

/** A step that is a command. */
export const isCode = (s: DraftStep) => s.run !== undefined

/** Where a workflow can run: the hub (no commands, or an environment) and
 * computers (always), as civex's `WorkflowDef.places`. */
export function placesOf(draft: WorkflowDraft): ('hub' | 'computers')[] {
  const commands = draft.steps.some(isCode)
  return [
    ...(!commands || draft.environment ? (['hub'] as const) : []),
    'computers',
  ]
}

type Doc = Document.Parsed | Document

/** Set `key` on `map` to `value`, or remove it when `value` is undefined;
 * a value that is already there is left as it is (with its comments). */
function put(doc: Doc, map: YAMLMap, key: string, value: unknown) {
  if (value === undefined) {
    map.delete(key)
    return
  }
  const current = map.get(key, true)
  const now =
    current && typeof current === 'object' && 'toJSON' in current
      ? (current as { toJSON: () => unknown }).toJSON()
      : current
  if (JSON.stringify(now) === JSON.stringify(value)) return
  map.set(key, doc.createNode(value))
}

/** The map at `key` inside `map`, made when it isn't one. */
function mapAt(doc: Doc, map: YAMLMap, key: string): YAMLMap {
  const node = map.get(key, true)
  if (isMap(node)) return node as YAMLMap
  const made = doc.createNode({}) as YAMLMap
  map.set(key, made)
  return made
}

/** Keep `map`'s entries in the order of `keys` (each must be in it), others
 * after them, as they were. */
function syncKeys(doc: Doc, map: YAMLMap, values: Record<string, unknown>) {
  for (const pair of [...map.items]) {
    const k = text((pair.key as { value?: unknown })?.value ?? pair.key)
    if (!(k in values)) map.delete(k)
  }
  for (const [k, v] of Object.entries(values)) put(doc, map, k, v)
}

function blank(value: unknown): boolean {
  return (
    value === undefined ||
    value === null ||
    value === '' ||
    (Array.isArray(value) && value.length === 0)
  )
}

/** Like `put` for a list: empty removes the key, but an empty list that is
 * already written stays as written. */
function putList(doc: Doc, map: YAMLMap, key: string, list: string[]) {
  if (list.length > 0) return put(doc, map, key, list)
  const current = map.get(key, true)
  if (isSeq(current) && current.items.length === 0) return
  map.delete(key)
}

/** Set `key` to `value` unless what is written already reads as it. */
function putAs(
  doc: Doc,
  map: YAMLMap,
  key: string,
  value: unknown,
  read: (raw: unknown) => unknown,
) {
  const now = map.get(key, true) as { toJSON?: () => unknown } | undefined
  const same =
    now?.toJSON !== undefined &&
    JSON.stringify(read(now.toJSON())) === JSON.stringify(read(value))
  if (value === undefined || !same) put(doc, map, key, value)
}

/** What a step gets and gives, in the shortest form that says it. */
function writePorts(doc: Doc, node: YAMLMap, step: DraftStep) {
  const run = isCode(step)
  const gets = Object.entries(step.gets).filter(([, port]) => port)
  putAs(
    doc,
    node,
    'gets',
    gets.length === 0
      ? undefined
      : gets.every(([slot, port]) => slot === port)
        ? gets.map(([, port]) => port)
        : Object.fromEntries(gets),
    readGets,
  )
  const gives = Object.entries(step.gives).map(([name, g]) => [
    name,
    g.keep ? g : ((run ? g.kind : g.slot) ?? name),
  ])
  putAs(
    doc,
    node,
    'gives',
    gives.length ? Object.fromEntries(gives) : undefined,
    (raw) => readGives(raw, run),
  )
}

function writeEnvironment(
  doc: Doc,
  root: YAMLMap,
  env: DraftEnvironment | null,
) {
  if (!env) return void root.delete('environment')
  const map = mapAt(doc, root, 'environment')
  put(doc, map, 'image', env.image || undefined)
  putList(doc, map, 'layers', env.layers)
}

/** `needs.resources`, only the keys set; other `needs` keys stay. */
function writeResources(doc: Doc, root: YAMLMap, r: DraftResources) {
  const given = Object.fromEntries(
    Object.entries(r).filter(([, v]) => v !== undefined && v !== ''),
  )
  const needs = root.get('needs', true)
  if (Object.keys(given).length === 0) {
    if (isMap(needs)) {
      needs.delete('resources')
      if (needs.items.length === 0) root.delete('needs')
    }
    return
  }
  syncKeys(doc, mapAt(doc, mapAt(doc, root, 'needs'), 'resources'), given)
}

/** `permissions:` with only what differs from the defaults. */
function writePermissions(doc: Doc, root: YAMLMap, p: DraftPermissions) {
  const values: Record<string, unknown> = {
    ...(p.review ? { review: true } : {}),
    ...(networkNode(p.network) ? { network: networkNode(p.network) } : {}),
    ...(p.secrets.length ? { secrets: p.secrets } : {}),
    ...(p.computer !== 'own_folder' ? { computer: p.computer } : {}),
  }
  if (Object.keys(values).length === 0) return void root.delete('permissions')
  syncKeys(doc, mapAt(doc, root, 'permissions'), values)
}

/** Move the top-level keys in `keys` to just before `anchor`. */
function moveBefore(root: YAMLMap, keys: Set<string>, anchor: string) {
  if (keys.size === 0) return
  const name = (p: { key: unknown }) =>
    text((p.key as { value?: unknown })?.value ?? p.key)
  const moved = root.items.filter((p) => keys.has(name(p)))
  const rest = root.items.filter((p) => !keys.has(name(p)))
  const at = rest.findIndex((p) => name(p) === anchor)
  if (at < 0) return
  root.items = [...rest.slice(0, at), ...moved, ...rest.slice(at)]
}

/** `content` with `draft` written into it. Only what the form owns changes;
 * a step keeps its node (and comments) when its id is kept. */
export function writeDraft(content: string, draft: WorkflowDraft): string {
  const doc = parseDocument(content || '{}')
  if (!isMap(doc.contents))
    doc.contents = doc.createNode({}) as unknown as typeof doc.contents
  const root = doc.contents as YAMLMap
  if (!content) root.flow = false // (a new one is written a key a line)

  put(doc, root, 'format', 2)
  put(doc, root, 'name', draft.name)
  put(doc, root, 'description', draft.description || undefined)
  // Off is written; on is the default, so a file without the key stays so.
  if (!draft.enabled) put(doc, root, 'enabled', false)
  else if (root.has('enabled')) put(doc, root, 'enabled', true)

  const made = new Set<string>()
  const topKeys = new Set(
    root.items.map((p) => text((p.key as { value?: unknown })?.value ?? p.key)),
  )
  const addTop = (key: string) => {
    if (!topKeys.has(key)) made.add(key)
  }

  const wantCreated = !!draft.schema && draft.onCreated
  const wantUpdated = !!draft.schema && draft.onUpdated
  // An empty group is no condition: nothing is written until one is chosen.
  const w = draft.onlyWhere as { and?: unknown[]; or?: unknown[] } | null
  const wantWhere =
    !!draft.schema &&
    w !== null &&
    !(Array.isArray(w.and) && w.and.length === 0) &&
    !(Array.isArray(w.or) && w.or.length === 0)
  if (
    wantCreated ||
    wantUpdated ||
    draft.schedule ||
    draft.after ||
    wantWhere ||
    isMap(root.get('triggers', true))
  ) {
    addTop('triggers')
    const triggers = mapAt(doc, root, 'triggers')
    if (wantCreated) {
      put(doc, mapAt(doc, triggers, 'record_created'), 'schema', draft.schema)
    } else triggers.delete('record_created')
    if (wantUpdated) {
      const upd = mapAt(doc, triggers, 'record_updated')
      put(doc, upd, 'schema', draft.schema)
      putList(doc, upd, 'fields', draft.watchFields)
    } else triggers.delete('record_updated')
    const s = draft.schedule
    if (s) {
      const sch = mapAt(doc, triggers, 'schedule')
      put(doc, sch, 'cron', s.cron)
      put(
        doc,
        sch,
        'schema',
        s.records && draft.schema ? draft.schema : undefined,
      )
      put(doc, sch, 'where', s.where ?? undefined)
      put(doc, sch, 'limit', s.limit ?? undefined)
    } else triggers.delete('schedule')
    if (draft.after) {
      const fin = mapAt(doc, triggers, 'workflow_finished')
      put(doc, fin, 'workflow', draft.after.workflow)
      // `succeeded` is the default: written only when it was already there.
      put(
        doc,
        fin,
        'when',
        draft.after.when === 'finished' || fin.has('when')
          ? draft.after.when
          : undefined,
      )
    } else triggers.delete('workflow_finished')
    put(doc, triggers, 'where', wantWhere ? draft.onlyWhere : undefined)
    // Keys the form doesn't own stay; with none left, no `triggers` at all.
    if (triggers.items.length === 0) root.delete('triggers')
  }

  if (draft.environment) addTop('environment')
  writeEnvironment(doc, root, draft.environment)
  if (Object.keys(draft.resources).length) addTop('needs')
  writeResources(doc, root, draft.resources)
  addTop('permissions')
  writePermissions(doc, root, draft.permissions)

  if (draft.inputs.length > 0) {
    const inputs = mapAt(doc, root, 'inputs')
    const keep = new Set(draft.inputs.map((i) => i.key))
    for (const pair of [...inputs.items]) {
      const k = text((pair.key as { value?: unknown })?.value ?? pair.key)
      if (!keep.has(k)) inputs.delete(k)
    }
    for (const input of draft.inputs) {
      const decl = mapAt(doc, inputs, input.key)
      put(doc, decl, 'type', input.type)
      put(doc, decl, 'label', input.label || undefined)
      if (input.type === 'value')
        put(
          doc,
          decl,
          'default',
          input.default == null || input.default === ''
            ? undefined
            : input.default,
        )
    }
  } else root.delete('inputs')

  const oldSteps = root.get('steps', true)
  const byId = new Map<string, YAMLMap>()
  if (isSeq(oldSteps)) {
    for (const item of oldSteps.items) {
      if (isMap(item)) byId.set(text(item.get('id')), item as YAMLMap)
    }
  }
  const steps = draft.steps.map((step) => {
    const node = byId.get(step.id) ?? (doc.createNode({}) as YAMLMap)
    put(doc, node, 'id', step.id)
    put(doc, node, 'name', step.name?.trim() || undefined)
    put(doc, node, 'uses', isCode(step) ? undefined : step.uses)
    put(doc, node, 'run', step.run)
    const config = Object.fromEntries(
      Object.entries(isCode(step) ? {} : step.config).filter(
        ([, v]) => !blank(v),
      ),
    )
    if (Object.keys(config).length)
      syncKeys(doc, mapAt(doc, node, 'config'), config)
    else node.delete('config')
    writePorts(doc, node, step)
    put(doc, node, 'if', step.condition.trim() || undefined)
    return node
  })
  const seq = isSeq(oldSteps) ? oldSteps : new YAMLSeq()
  seq.items = steps
  if (!isSeq(oldSteps)) root.set('steps', seq)
  moveBefore(root, made, 'steps')
  const out = doc.toString({ lineWidth: 0, flowCollectionPadding: false })
  // Nothing the form owns changed: the file is left exactly as it was.
  const before = parseDocument(content || '{}').toJS()
  return JSON.stringify(doc.toJS()) === JSON.stringify(before) && content
    ? content
    : out
}

/** `steps` with the port `from` called `to` wherever it is given, got or read
 * by an `if:`. A step keeps its own name for it: a script reads `in/<that>`. */
export function renamePort(
  steps: DraftStep[],
  from: string,
  to: string,
): DraftStep[] {
  if (from === to) return steps
  const swap = (name: string) => (name === from ? to : name)
  return steps.map((s) => ({
    ...s,
    gets: Object.fromEntries(
      Object.entries(s.gets).map(([slot, port]) => [slot, swap(port)]),
    ),
    gives: Object.fromEntries(
      Object.entries(s.gives).map(([name, g]) => [swap(name), g]),
    ),
    // (words in quotes are values, not ports)
    condition: s.condition.replace(/'[^']*'|"[^"]*"|\w+/g, swap),
  }))
}

/** A name for a new step or port from `base`, not used by another:
 * `read_a_file`, `read_a_file_2`, … */
export function newStepId(base: string, taken: Iterable<string>): string {
  const slug =
    base
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^[^a-z]+|_+$/g, '') // (a name starts with a letter)
      .slice(0, 40) || 'step'
  const used = new Set(taken)
  if (!used.has(slug)) return slug
  for (let n = 2; ; n++) if (!used.has(`${slug}_${n}`)) return `${slug}_${n}`
}

/** A file name stem from a workflow's name: what a new one is saved as. */
export function stemFor(name: string): string {
  return (
    name
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 60) || 'workflow'
  )
}
