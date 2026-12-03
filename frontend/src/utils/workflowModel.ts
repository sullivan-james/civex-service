import type { FilterTreeWire } from './filterTree'
import { fileLine } from './stepLanguage'
import {
  isMap,
  isScalar,
  isSeq,
  parseDocument,
  type Scalar,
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
  /** A step that runs a folder of the workflow's files (`uses: ./folder`),
   * with the values of its options in `with`. */
  uses?: string
  with?: Record<string, unknown>
  /** A step that is shell commands (`run:`), with what sits beside it. */
  run?: DraftRun
  /** Run once per item of this output (`for_each: step.output`). */
  forEach?: string
}

export interface DraftRun {
  /** The line that runs it; for a `file:` step, the one civex derives. */
  command: string
  /** `file: clean.py`: the step's code is that file of the workflow's folder. */
  file?: string
  /** The container image it runs in; '' = the workflow's, or this machine. */
  image: string
  /** Lines run once on top of the image (`pip install …`). */
  setup: string[]
  /** The file fields it is given; empty = every file. */
  files: string[]
  /** The named outputs it promises (`outputs:`). */
  outputs: string[]
  /** `context:` and `lookup:` as written: shown as inputs, kept as they are. */
  context?: Record<string, unknown>
  lookup?: Record<string, unknown>
  /** It names child records of its own (`children:`), kept as written. */
  ownChildren?: boolean
}

/** The child records of the run's records a step is given (`children:`). */
export interface DraftChild {
  schema: string
  /** The child file fields staged for it; empty = none, only their fields. */
  files: string[]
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
  /** `runs_on: server`: a host runs it, not this computer. */
  runsOn: 'device' | 'server'
  /** The addresses it may reach; null = no internet (`network: none`). */
  network: string[] | null
  /** The environment (container image) of every `run:` step naming none. */
  image: string
  children: DraftChild[]
  inputs: DraftInput[]
  steps: DraftStep[]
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
    runsOn: 'device',
    network: null,
    image: '',
    children: [],
    inputs: [],
    steps: [],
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

/** What a `run:` step holds: `run: |` text with its other keys beside it, or
 * `run:` as a mapping (`command`, `image`, …). */
function readRun(step: Record<string, unknown>): DraftRun {
  const file = typeof step.file === 'string' ? step.file : undefined
  const held =
    typeof step.run === 'string' || file !== undefined ? step : plain(step.run)
  const command = typeof step.run === 'string' ? step.run : held.command
  return {
    command: file !== undefined ? fileLine(file) : text(command),
    ...(file !== undefined ? { file } : {}),
    image: text(held.image),
    setup:
      typeof held.setup === 'string'
        ? held.setup.trim()
          ? [held.setup]
          : []
        : strings(held.setup),
    files: strings(held.files),
    outputs: strings(held.outputs),
    ...(held.context ? { context: plain(held.context) } : {}),
    ...(held.lookup ? { lookup: plain(held.lookup) } : {}),
    ...(held.children ? { ownChildren: true } : {}),
  }
}

function readNetwork(needs: unknown): string[] | null {
  const network = plain(needs).network
  return Array.isArray(network) ? network.map(text) : null
}

function readChildren(value: unknown): DraftChild[] {
  if (Array.isArray(value))
    return value.map((n) => ({ schema: text(n), files: [] }))
  return Object.entries(plain(value)).map(([schema, spec]) => ({
    schema,
    files: strings(plain(spec).files),
  }))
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
      ...(typeof step.uses === 'string'
        ? { uses: step.uses, with: { ...plain(step.with) } }
        : {}),
      ...((step.run !== undefined || typeof step.file === 'string') &&
      step.uses === undefined
        ? { run: readRun(step) }
        : {}),
      ...(typeof step.for_each === 'string' ? { forEach: step.for_each } : {}),
    }
  })
  const given =
    Array.isArray(wf.children) || Object.keys(plain(wf.children)).length > 0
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
      runsOn: wf.runs_on === 'server' ? 'server' : 'device',
      network: readNetwork(wf.needs),
      image: text(wf.image),
      children: readChildren(wf.children),
      inputs,
      steps: withImplicitApply(steps, given),
    },
  }
}

/** The built-in step that writes what the code steps above it would change. */
export const APPLY_STEP = 'civex.apply@1'

/** A step whose code runs (commands, a file, a step folder). */
export const isCode = (s: DraftStep) => !!s.run || s.uses !== undefined

/** What a step did to records on the last test, as far as a count goes. */
export interface MadeCounts {
  fields: string[]
  files: number
  created: number
}

const counted = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`

/** What a Save to record step at `index` takes, in one line: "Saves what
 * step 1 (ctr) made: 54 fields, 1 file" (the code steps since the one before
 * it, each by number and name; the counts once a test has said them). */
export function savesChangesFrom(
  steps: DraftStep[],
  index: number,
  made?: (id: string) => MadeCounts | null | undefined,
): string {
  const from: number[] = []
  for (let i = index - 1; i >= 0; i--) {
    if (steps[i].plugin === APPLY_STEP) break
    if (isCode(steps[i])) from.unshift(i)
  }
  if (!from.length) return 'No code step above to save from.'
  const each = from.map(
    (i) => `${i + 1} (${steps[i].name?.trim() || steps[i].id})`,
  )
  const who =
    each.length > 1
      ? `${each.slice(0, -1).join(', ')} and ${each[each.length - 1]}`
      : each[0]
  const line = `Saves what step${from.length > 1 ? 's' : ''} ${who} made`
  const known = from.map((i) => made?.(steps[i].id)).filter((m) => !!m)
  if (!known.length) return line
  const fields = new Set(known.flatMap((m) => m.fields)).size
  const files = known.reduce((n, m) => n + m.files, 0)
  const created = known.reduce((n, m) => n + m.created, 0)
  const parts = [
    created ? counted(created, 'new record') : '',
    fields ? counted(fields, 'field') : '',
    files ? counted(files, 'file') : '',
  ].filter(Boolean)
  return parts.length ? `${line}: ${parts.join(', ')}` : line
}

/** A code step handed records read from the project (`children:`). */
const readsProject = (s: DraftStep, children: boolean) =>
  !!s.run && (!!s.run.ownChildren || children)

/** A step that should come after an Apply: a built-in, or code handed
 * records from the project. */
const needsApplied = (s: DraftStep, children: boolean) =>
  s.plugin !== APPLY_STEP && (!isCode(s) || readsProject(s, children))

/** `steps` of a workflow written before Apply steps, with Apply where civex
 * runs one (and the builder writes it on the next save): before a built-in
 * after code, before code handed child records after code, and at the end
 * when code is last. A workflow with an Apply is left as it is. */
export function withImplicitApply(
  steps: DraftStep[],
  children = false,
): DraftStep[] {
  if (steps.some((s) => s.plugin === APPLY_STEP)) return steps
  const taken = new Set(steps.map((s) => s.id))
  const apply = (): DraftStep => {
    const id = newStepId('apply', taken)
    taken.add(id)
    return { id, plugin: APPLY_STEP, config: {}, inputs: {}, condition: '' }
  }
  const out: DraftStep[] = []
  let dirty = false
  for (const s of steps) {
    if (dirty && needsApplied(s, children)) {
      out.push(apply())
      dirty = false
    }
    out.push(s)
    dirty = dirty || isCode(s)
  }
  if (dirty) out.push(apply())
  return out.length === steps.length ? steps : out
}

/** What a step should say about the Apply before it: a step that needs
 * what code above it changed, with no Apply between them. */
export function applyHint(
  steps: DraftStep[],
  index: number,
  children = false,
): string | null {
  const step = steps[index]
  if (!step || !needsApplied(step, children)) return null
  for (let i = index - 1; i >= 0; i--) {
    if (steps[i].plugin === APPLY_STEP) return null
    if (isCode(steps[i]))
      return "Doesn't see the changes above until Save to record."
  }
  return null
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

/** `setup:` as a block of text (`setup: |`) once it is one entry, as the
 * Prepare box writes it; a list nobody changed stays a list. */
function putSetup(doc: Doc, map: YAMLMap, setup: string[]) {
  if (setup.length !== 1) return putList(doc, map, 'setup', setup)
  const current = map.get('setup', true)
  if (isScalar(current) && current.value === setup[0]) return
  if (
    isSeq(current) &&
    current.items.length === 1 &&
    String(current.toJSON()[0]) === setup[0]
  )
    return
  const node = doc.createNode(setup[0]) as Scalar
  if (setup[0].includes('\n')) node.type = 'BLOCK_LITERAL'
  map.set('setup', node)
}

/** A `run:` step's keys. `run: |` keeps its other keys beside it; `run:` as a
 * mapping keeps them inside, the commands under `command`. */
function writeRun(doc: Doc, node: YAMLMap, run: DraftRun) {
  if (run.file !== undefined) {
    // The file says how it runs: no `run:` beside it.
    node.delete('run')
    put(doc, node, 'file', run.file)
  } else node.delete('file')
  const held = node.get('run', true)
  const inside = isMap(held)
  const holder = inside ? (held as YAMLMap) : node
  if (run.file === undefined && !inside) put(doc, node, 'run', run.command)
  if (inside) put(doc, holder, 'command', run.command)
  put(doc, holder, 'image', run.image || undefined)
  putSetup(doc, holder, run.setup)
  putList(doc, holder, 'files', run.files)
  putList(doc, holder, 'outputs', run.outputs)
}

/** `children:` as a list of kinds while none asks for files, else a mapping;
 * a kind's `where` and `limit` are left as they are. */
function writeChildren(
  doc: Doc,
  root: YAMLMap,
  children: DraftChild[],
  addTop: (key: string) => void,
) {
  if (children.length === 0) return void root.delete('children')
  const current = root.get('children', true)
  const wantMap = children.some((c) => c.files.length > 0)
  if (isSeq(current) && !wantMap) {
    const names = children.map((c) => c.schema)
    put(doc, root, 'children', names)
    return
  }
  addTop('children')
  const map = isMap(current) ? current : (doc.createNode({}) as YAMLMap)
  for (const p of [...map.items]) {
    const k = text((p.key as { value?: unknown })?.value ?? p.key)
    if (!children.some((c) => c.schema === k)) map.delete(k)
  }
  for (const c of children) {
    const spec = map.get(c.schema, true)
    if (c.files.length === 0 && !isMap(spec)) {
      if (!map.has(c.schema)) map.set(c.schema, doc.createNode({}))
      continue
    }
    putList(doc, mapAt(doc, map, c.schema), 'files', c.files)
  }
  root.set('children', map)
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

  if (draft.runsOn === 'server') {
    addTop('runs_on')
    put(doc, root, 'runs_on', 'server')
  } else if (root.has('runs_on')) put(doc, root, 'runs_on', 'device')

  if (draft.network !== null) {
    addTop('needs')
    put(doc, mapAt(doc, root, 'needs'), 'network', draft.network)
  } else {
    const needs = root.get('needs', true)
    if (isMap(needs)) {
      needs.delete('network')
      if (needs.items.length === 0) root.delete('needs')
    }
  }

  addTop('image')
  put(doc, root, 'image', draft.image || undefined)
  writeChildren(doc, root, draft.children, addTop)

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
      node.delete('uses')
      node.delete('with')
      node.delete('plugin')
      writeRun(doc, node, step.run)
    } else if (step.uses !== undefined) {
      put(doc, node, 'uses', step.uses)
      node.delete('plugin')
      node.delete('config')
      const given = Object.fromEntries(
        Object.entries(step.with ?? {}).filter(([, v]) => !blank(v)),
      )
      if (Object.keys(given).length)
        syncKeys(doc, mapAt(doc, node, 'with'), given)
      else node.delete('with')
    } else {
      node.delete('uses')
      node.delete('with')
      put(doc, node, 'plugin', step.plugin)
    }
    const config = Object.fromEntries(
      Object.entries(step.config).filter(([, v]) => !blank(v)),
    )
    if (step.uses !== undefined || step.run !== undefined) {
      // a folder or a `run:` step has no `config` of the form's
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
    put(doc, node, 'for_each', step.forEach || undefined)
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
 * `to`: in inputs, `for_each`, the `if:` text and any text in the step's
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
    ...(s.with ? { with: swap(s.with) as Record<string, unknown> } : {}),
    ...(s.forEach ? { forEach: s.forEach.replace(pat, to) } : {}),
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
