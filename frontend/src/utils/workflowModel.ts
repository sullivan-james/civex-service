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

export interface DraftStep {
  id: string
  /** What the step is called on screen (`name:`); other steps refer to it by
   * `id`, which a rename leaves as it is. */
  name?: string
  plugin: string
  config: Record<string, unknown>
  /** input name -> "step_id.output_name" (or "__input__.name") */
  inputs: Record<string, string>
  /** The step's `if:`, or '' for none. */
  condition: string
  /** A step that is one command line (`run:`), with what sits beside it. */
  run?: DraftRun
}

export interface DraftRun {
  /** The command line, run with bash in the workflow's folder. */
  command: string
  /** The file fields it is given; empty = every file. */
  files: string[]
}

/** Per place, what is set up before the steps run (`setup:`). */
export interface DraftSetup {
  /** On the hub: a pinned base image and commands on top; null = none (a
   * workflow with commands then can't run on the hub). */
  hub: { image: string; commands: string[] } | null
  /** On computers: commands run in the workflow's folder (no root). */
  computer: { commands: string[] }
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
  /** `data`: the records it changes; empty = left out (built-in steps save
   * what they say, commands nothing). */
  data: DataRule[]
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
  /** The key steps use: `__input__.<key>`. */
  key: string
  type: 'files' | 'value'
  label: string
  /** For a value: what it is when none is given (a number or text, as
   * written); null: none. */
  default?: unknown
}

export interface WorkflowDraft {
  name: string
  description: string
  enabled: boolean
  /** The kind of record it runs on. */
  schema: string
  onCreated: boolean
  onUpdated: boolean
  /** The fields whose change starts it; empty = any field. */
  watchFields: string[]
  schedule: DraftSchedule | null
  after: DraftAfter | null
  /** `triggers.where`: what starts it by itself skips records not matching. */
  onlyWhere: FilterTreeWire | null
  setup: DraftSetup
  resources: DraftResources
  permissions: DraftPermissions
  inputs: DraftInput[]
  steps: DraftStep[]
}

/** What a workflow changes on one collection or kind (`permissions.data`). */
export type ChangeOp =
  'add' | 'update' | 'delete' | 'add_files' | 'remove_files'
export const CHANGE_OPS: ChangeOp[] = [
  'add',
  'update',
  'delete',
  'add_files',
  'remove_files',
]
export interface DataRule {
  collection?: string
  kind?: string
  /** The fields an update or file change may touch; undefined = all. */
  fields?: string[]
  can: ChangeOp[]
}

function readData(raw: unknown): DataRule[] {
  if (!Array.isArray(raw)) return []
  return raw.flatMap((r) => {
    const e = plain(r)
    const can = (Array.isArray(e.can) ? e.can : []).filter((o): o is ChangeOp =>
      CHANGE_OPS.includes(o as ChangeOp),
    )
    const rule: DataRule = { can }
    if (typeof e.collection === 'string') rule.collection = e.collection
    if (typeof e.kind === 'string') rule.kind = e.kind
    if (Array.isArray(e.fields)) rule.fields = e.fields.map(String)
    return rule.collection || rule.kind ? [rule] : []
  })
}

/** A rule as written: only the keys it sets. */
function ruleNode(r: DataRule): Record<string, unknown> {
  return {
    ...(r.collection ? { collection: r.collection } : {}),
    ...(r.kind ? { kind: r.kind } : {}),
    ...(r.fields ? { fields: r.fields } : {}),
    can: r.can,
  }
}

/** The draft with `fields` of a kind or collection allowed to change by
 * `ops` (default: edit): merged into its rule when there is one, else a new
 * rule. No fields = every field. */
export function allowRule(
  draft: WorkflowDraft,
  target: { kind?: string; collection?: string },
  fields: string[] = [],
  ops: ChangeOp[] = ['update'],
): WorkflowDraft {
  const same = (r: DataRule) =>
    target.collection
      ? r.collection === target.collection
      : !!target.kind && r.kind === target.kind && !r.collection
  const data = draft.permissions.data
  const at = data.findIndex(same)
  const union = <T>(a: T[], b: T[]) => [
    ...a,
    ...b.filter((x) => !a.includes(x)),
  ]
  const rule: DataRule =
    at >= 0
      ? {
          ...data[at],
          can: union(data[at].can, ops),
          fields:
            data[at].fields === undefined || fields.length === 0
              ? undefined
              : union(data[at].fields!, fields),
        }
      : {
          ...(target.collection
            ? { collection: target.collection }
            : { kind: target.kind }),
          ...(fields.length ? { fields } : {}),
          can: ops,
        }
  if (rule.fields === undefined) delete rule.fields
  return {
    ...draft,
    permissions: {
      ...draft.permissions,
      data:
        at >= 0 ? data.map((r, i) => (i === at ? rule : r)) : [...data, rule],
    },
  }
}

export const INPUT_SOURCE = '__input__'
/** `__record__.<field>`: a field or file of the record the workflow runs on. */
export const RECORD_SOURCE = '__record__'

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
    setup: { hub: null, computer: { commands: [] } },
    resources: {},
    permissions: emptyPermissions(),
    inputs: [],
    steps: [],
  }
}

export function emptyPermissions(): DraftPermissions {
  return {
    data: [],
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

function stringMap(value: unknown): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(plain(value))) out[k] = text(v)
  return out
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.map(text) : []
}

function readSetup(raw: unknown): DraftSetup {
  const setup = plain(raw)
  const hub = setup.hub ? plain(setup.hub) : null
  return {
    hub: hub
      ? { image: text(hub.image), commands: strings(hub.commands) }
      : null,
    computer: { commands: strings(plain(setup.computer).commands) },
  }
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
    data: readData(p.data),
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
  if (wf.steps !== undefined && !Array.isArray(wf.steps)) {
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
    return {
      id: text(step.id),
      ...(typeof step.name === 'string' && step.name.trim()
        ? { name: step.name }
        : {}),
      plugin: text(step.plugin),
      config: { ...plain(step.config) },
      inputs: stringMap(step.inputs),
      condition: text(step.if),
      ...(step.run !== undefined
        ? { run: { command: text(step.run), files: strings(step.files) } }
        : {}),
    }
  })
  const inputs = Object.entries(plain(wf.inputs)).map(([key, v]) => {
    const decl = plain(v)
    return {
      key,
      type: decl.type === 'value' ? ('value' as const) : ('files' as const),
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
        text(wf.record_schema) ||
        text(created?.schema) ||
        text(updated?.schema) ||
        text(sched?.schema),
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
      setup: readSetup(wf.setup),
      resources: readResources(wf.needs),
      permissions: readPermissions(wf.permissions),
      inputs,
      steps,
    },
  }
}

/** A step whose code runs (a command line). */
export const isCode = (s: DraftStep) => !!s.run

/** Where a workflow can run: the hub (no commands, or a hub setup) and
 * computers (always), as civex's `WorkflowDef.places`. */
export function placesOf(draft: WorkflowDraft): ('hub' | 'computers')[] {
  const commands = draft.steps.some(isCode)
  return [
    ...(!commands || draft.setup.hub ? (['hub'] as const) : []),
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

/** A `run:` step's keys: the command line, and the files it is given. */
function writeRun(doc: Doc, node: YAMLMap, run: DraftRun) {
  put(doc, node, 'run', run.command)
  putList(doc, node, 'files', run.files)
}

/** `setup:` with a place's map only when it says something. */
function writeSetup(doc: Doc, root: YAMLMap, setup: DraftSetup) {
  const hub = setup.hub
  const computer = setup.computer.commands
  if (!hub && computer.length === 0) return void root.delete('setup')
  const map = mapAt(doc, root, 'setup')
  if (hub) {
    const h = mapAt(doc, map, 'hub')
    put(doc, h, 'image', hub.image || undefined)
    putList(doc, h, 'commands', hub.commands)
  } else map.delete('hub')
  if (computer.length)
    putList(doc, mapAt(doc, map, 'computer'), 'commands', computer)
  else map.delete('computer')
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
  const rules = p.data.filter((r) => (r.collection || r.kind) && r.can.length)
  const values: Record<string, unknown> = {
    ...(rules.length ? { data: rules.map(ruleNode) } : {}),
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

  put(doc, root, 'name', draft.name)
  put(doc, root, 'description', draft.description || undefined)
  // Off is written; on is the default, so a file without the key stays so.
  if (!draft.enabled) put(doc, root, 'enabled', false)
  else if (root.has('enabled')) put(doc, root, 'enabled', true)
  put(doc, root, 'record_schema', draft.schema || undefined)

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

  if (draft.setup.hub || draft.setup.computer.commands.length) addTop('setup')
  writeSetup(doc, root, draft.setup)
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
    if (step.run !== undefined) {
      node.delete('plugin')
      writeRun(doc, node, step.run)
    } else {
      node.delete('run')
      node.delete('files')
      put(doc, node, 'plugin', step.plugin)
    }
    const config = Object.fromEntries(
      Object.entries(step.config).filter(([, v]) => !blank(v)),
    )
    if (step.run !== undefined) {
      // a `run:` step has no `config` of the form's
    } else if (Object.keys(config).length)
      syncKeys(doc, mapAt(doc, node, 'config'), config)
    else node.delete('config')
    const inputs = Object.fromEntries(
      Object.entries(step.inputs).filter(([, v]) => !blank(v)),
    )
    if (Object.keys(inputs).length)
      syncKeys(doc, mapAt(doc, node, 'inputs'), inputs)
    else node.delete('inputs')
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

/** An id for a new step from its action's name, not used by another step:
 * `read_a_file`, `read_a_file_2`, … */
/** `steps` with every mention of the reference `from` (`__input__.n`) made
 * `to`: in inputs, the `if:` text and any text in the step's
 * settings, as civex's own upgrades retarget a reference. */
export function renameRef(
  steps: DraftStep[],
  from: string,
  to: string,
): DraftStep[] {
  const pat = new RegExp(
    `(?<![\\w.-])${from.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\w.-])`,
    'g',
  )
  const swap = (v: unknown): unknown =>
    typeof v === 'string'
      ? v.replace(pat, to)
      : Array.isArray(v)
        ? v.map(swap)
        : v && typeof v === 'object'
          ? Object.fromEntries(
              Object.entries(v as Record<string, unknown>).map(([k, x]) => [
                k,
                swap(x),
              ]),
            )
          : v
  return steps.map((s) => ({
    ...s,
    inputs: swap(s.inputs) as Record<string, string>,
    condition: s.condition.replace(pat, to),
    config: swap(s.config) as Record<string, unknown>,
  }))
}

export function newStepId(base: string, taken: Iterable<string>): string {
  const slug =
    base
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_+|_+$/g, '')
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
