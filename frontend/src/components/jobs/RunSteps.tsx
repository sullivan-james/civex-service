import { useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Badge, Button, Disclosure, Spinner } from '../ui'
import { ArrowDown } from '../ui/icons'
import {
  runsApi,
  type RunStepDetail,
  type RunStepProblem,
  type StepExecution,
} from '../../api/workflows'
import { ApiError } from '../../api/client'
import { useWorkflow } from '../../hooks/useWorkflows'
import { useSteps } from '../../hooks/useSteps'
import { useSchemas } from '../../hooks/useSchemas'
import { useCollections } from '../../hooks/useCollections'
import { readDraft, type DraftStep } from '../../utils/workflowModel'
import { APPLY_PLUGIN as APPLY_STEP } from '../../pages/runSummary'
import type { SaveStage } from '../../api/saveStage'
import { SaveRows } from './SaveRows'
import { stepName } from '../../utils/workflowFlow'
import { settingsOf } from '../../utils/pluginSettings'
import { GLOSSARY, stepStatusLabel } from '../../utils/glossary'
import { gaveLine, gaveOf } from '../../utils/stepGave'
import { formatElapsed } from '../../pages/hostedRuns'
import { StepSays } from '../workflows/builder/StepSays'
import { GavePreview } from '../workflows/builder/StepGave'
import { RecordLink } from '../records/RecordLink'
import StepBuilt from './StepBuilt'
import LiveLog from './LiveLog'
import {
  changesSentence,
  ChangesTables,
  type KindChanges,
} from '../workflows/ChangesSummary'
import { formatBytes } from '../../utils/format'
import { beforeText, preparedText } from '../../utils/stepBuilt'

const VARIANT: Record<string, 'success' | 'danger' | 'accent' | 'default'> = {
  completed: 'success',
  success: 'success',
  failed: 'danger',
  running: 'accent',
}

/** The input a Files step is handed when the run starts. */
const CHOSEN = 'provided'
/** What an input's items are called, by the input's usual names. */
const UNITS: Record<string, string> = {
  [CHOSEN]: 'file',
  files: 'file',
  rows: 'row',
  table: 'row',
  records: 'record',
}
/** Records or fields named before "+N more". */
const SHOWN = 5

const plural = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`

/** "8 files not saved: no name matched `x`" and its first examples. */
export function ProblemLine({
  problem,
  unit,
}: {
  problem: RunStepProblem
  unit: string
}) {
  const shown = problem.examples.filter(Boolean)
  const more = problem.count - shown.length
  return (
    <li>
      <span className="font-medium">
        {plural(problem.count, unit)} not saved:
      </span>{' '}
      {problem.reason}
      {shown.length > 0 && (
        <ul className="mt-1 max-h-60 overflow-auto font-mono text-xs text-fg-muted">
          {shown.map((name, i) => (
            <li key={i} className="[overflow-wrap:anywhere]">
              {name}
            </li>
          ))}
          {more > 0 && <li>… and {more.toLocaleString()} more</li>}
        </ul>
      )}
    </li>
  )
}

/** "Saved 25 records (3 new)" for Save to record; else what the step
 * proposed, as the step itself saves nothing: "Proposed: 8 new · 3 updated". */
function savedText(
  saved: NonNullable<RunStepDetail['saved']>,
  apply: boolean,
): string {
  if (apply) {
    const n = saved.created + saved.updated
    if (n === 0) return 'Saved nothing'
    return `Saved ${plural(n, 'record')}${
      saved.created ? ` (${saved.created.toLocaleString()} new)` : ''
    }`
  }
  const parts = [
    saved.created && `${saved.created.toLocaleString()} new`,
    saved.updated && `${saved.updated.toLocaleString()} updated`,
    saved.unchanged && `${saved.unchanged.toLocaleString()} unchanged`,
    saved.not_saved && `${saved.not_saved.toLocaleString()} not saved`,
    saved.not_for_step &&
      `${plural(saved.not_for_step, saved.unit)} not for this step`,
  ].filter(Boolean)
  return parts.length ? `Proposed: ${parts.join(' · ')}` : 'Proposed nothing'
}

interface Saved {
  id: string
  action: string
}

const savedRecords = (outputs: RunStepDetail['outputs']): Saved[] =>
  Array.isArray(outputs?.records_saved)
    ? (outputs.records_saved as Saved[]).filter(
        (r) => r && typeof r.id === 'string',
      )
    : []

/** A list that shows its first few and opens to the rest. */
function More<T>({
  items,
  render,
}: {
  items: T[]
  render: (item: T, i: number) => ReactNode
}) {
  const [all, setAll] = useState(false)
  const list = all ? items : items.slice(0, SHOWN)
  return (
    <>
      {list.map(render)}
      {items.length > SHOWN && (
        <Button variant="link" size="sm" onClick={() => setAll((a) => !a)}>
          {all ? 'Fewer' : `+${(items.length - SHOWN).toLocaleString()} more`}
        </Button>
      )}
    </>
  )
}

/** A value, whole: a file by name, size and type. */
function shortValue(v: unknown): string {
  if (v === null || v === undefined) return '—'
  if (Array.isArray(v)) return plural(v.length, 'item')
  if (typeof v === 'object') {
    const f = v as { file?: string; size?: number; type?: string }
    if (typeof f.file === 'string')
      return [f.file, f.size != null && formatBytes(f.size), f.type]
        .filter(Boolean)
        .join(' · ')
    return plural(Object.keys(v).length, 'value')
  }
  return String(v)
}

function Values({
  values,
  short = false,
}: {
  values: Record<string, unknown>
  /** The first few, with "+N more" for the rest (a record's fields). */
  short?: boolean
}) {
  const [all, setAll] = useState(false)
  const every = Object.entries(values)
  if (every.length === 0) return <p className="text-fg-muted">—</p>
  const cut = short && !all && every.length > SHOWN + 1
  const rows = cut ? every.slice(0, SHOWN) : every
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
      {cut && (
        <div className="order-last col-span-2">
          <Button variant="link" size="sm" onClick={() => setAll(true)}>
            +{(every.length - SHOWN).toLocaleString()} more fields
          </Button>
        </div>
      )}
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-fg-muted">{k}</dt>
          <dd className="min-w-0 font-mono text-xs [overflow-wrap:anywhere]">
            {shortValue(v)}
          </dd>
        </div>
      ))}
    </dl>
  )
}

const Label = ({ children }: { children: ReactNode }) => (
  <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-fg-muted">
    {children}
  </h4>
)

/** Where the run keeps what it handed a step (`step_flow.GIVEN_KEY`). */
const GIVEN = 'civex:given'
/** A program step (`run:`); every other step runs on the server itself. */
const PROGRAM_STEP = 'civex.step'

interface Given {
  count?: number
  records?: {
    id: string
    name?: string | null
    schema?: string | null
    fields?: Record<string, unknown>
  }[]
  files?: string[]
  staged?: number
  from?: Record<string, string[]>
  changes?: {
    step: string
    set: number
    created: number
    deleted: number
    fields: string[]
  }[]
}

type Flow = Awaited<ReturnType<typeof runsApi.step>>

/** One step as the host kept it: on `record`, else on all it got. */
function useStepFlow(
  runId: string,
  stepId: string,
  record?: string | null,
  enabled = true,
) {
  return useQuery({
    enabled,
    queryKey: ['run-step', runId, stepId, record ?? ''],
    queryFn: () => runsApi.step(runId, stepId, record ?? undefined),
    staleTime: 60_000,
    retry: false,
  })
}

const kindsOf = (outputs: Flow['outputs']): KindChanges[] => {
  const u = (outputs ?? {}).updates as { kinds?: KindChanges[] } | undefined
  return Array.isArray(u?.kinds) ? u.kinds : []
}

/** What a step gave: its named results, without the counts its changes
 * already say. */
const gaveOfFlow = (data: Flow) => {
  const counted = kindsOf(data.outputs).length > 0
  return gaveOf(data).filter((g) => !(counted && g.name === 'files'))
}

/** The files a result names, with their sizes when kept: "a.png (2 KB)". */
const filesOf = (v: unknown): string[] =>
  Array.isArray(v)
    ? v
        .filter((f) => f && typeof f === 'object' && 'name' in f)
        .map((f: { name: string; size?: number }) =>
          typeof f.size === 'number'
            ? `${f.name} (${formatBytes(f.size)})`
            : f.name,
        )
    : []

/** What a step got: its records (one with its fields, many by name), the
 * files staged for it, what it took from earlier steps, and for Save to
 * record the changes it saved. */
function GotList({
  given,
  stepIndex,
}: {
  given: Given
  stepIndex: (id: string) => number
}) {
  const records = given.records ?? []
  const count = given.count ?? records.length
  const from = (id: string) => {
    const i = stepIndex(id)
    return i >= 0 ? `step ${i + 1} (${stepName(id)})` : stepName(id)
  }
  return (
    <div className="flex flex-col gap-2">
      {records.length === 1 && count === 1 ? (
        <div className="flex flex-col gap-1">
          <RecordLink id={records[0].id} fallback={records[0].name ?? ''} />
          <Values values={records[0].fields ?? {}} short />
        </div>
      ) : (
        count > 0 &&
        !given.changes && (
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span>{plural(count, 'record')}:</span>
            <More
              items={records}
              render={(r) => (
                <RecordLink key={r.id} id={r.id} fallback={r.name ?? ''} />
              )}
            />
          </p>
        )
      )}
      {given.staged != null && given.staged > 0 && (
        <p>
          {plural(given.staged, 'file')}
          {given.files && given.files.length > 0 && (
            <span className="text-fg-muted">
              {' '}
              from {given.files.join(', ')}
            </span>
          )}
        </p>
      )}
      {Object.entries(given.from ?? {}).map(([step, names]) => (
        <p key={step}>
          {names.join(', ')}
          <span className="text-fg-muted"> from {from(step)}</span>
        </p>
      ))}
      {(given.changes ?? []).map((c) => (
        <p key={c.step}>
          {[
            c.set && `${plural(c.set, 'record')} to change`,
            c.created && `${c.created.toLocaleString()} to create`,
            c.deleted && `${c.deleted.toLocaleString()} to delete`,
          ]
            .filter(Boolean)
            .join(', ') || 'Nothing'}
          <span className="text-fg-muted">
            {' '}
            from {from(c.step)}
            {c.fields.length > 0 && `: ${c.fields.join(', ')}`}
          </span>
        </p>
      ))}
    </div>
  )
}
/** Where what each step took in and gave comes from: kept by the host for a
 * run (read when a step is opened), or handed over whole (a trial). */
export type FlowSource =
  | { kind: 'run'; runId: string; record?: string | null }
  | { kind: 'inline'; of: (stepId: string) => Flow | null }

function useFlow(source: FlowSource | null, stepId: string, fetch: boolean) {
  const run = source?.kind === 'run' ? source : null
  const q = useStepFlow(run?.runId ?? '', stepId, run?.record, !!run && fetch)
  if (source?.kind === 'inline')
    return {
      data: source.of(stepId) ?? undefined,
      isLoading: false,
      error: null,
    }
  if (!run) return { data: undefined, isLoading: false, error: null }
  return { data: q.data, isLoading: q.isLoading, error: q.error }
}

/** Outputs said elsewhere: warnings on the step, the environment above. */
const INTERNAL = new Set(['warnings', 'environment'])
const empty = (v: unknown) =>
  v == null ||
  v === '' ||
  (Array.isArray(v) && v.length === 0) ||
  (typeof v === 'object' && Object.keys(v as object).length === 0)

/** The outputs a step gave that are not said elsewhere: shown under Raw. */
const rawOutputs = (data: Flow) => {
  const shown = new Set([
    'updates',
    'files',
    'log',
    'setup_log',
    'notes',
    ...gaveOfFlow(data).map((g) => g.name),
  ])
  return Object.fromEntries(
    Object.entries(data.outputs ?? {}).filter(
      ([k, v]) =>
        !shown.has(k) &&
        !INTERNAL.has(k) &&
        !k.startsWith('records_') &&
        !empty(v),
    ),
  )
}

/** What a step got, as kept: its records with their fields, its files and
 * what it took from earlier steps. `fallback` when nothing is kept. */
function FlowGot({
  source,
  stepId,
  stepIndex,
  fallback,
}: {
  source: FlowSource
  stepId: string
  stepIndex: (id: string) => number
  fallback: ReactNode
}) {
  const { data, isLoading } = useFlow(source, stepId, true)
  if (isLoading) return <Spinner />
  const { [GIVEN]: given, ...inputs } = (data?.inputs ?? {}) as Record<
    string,
    unknown
  >
  if (!given && Object.keys(inputs).length === 0) return <>{fallback}</>
  return (
    <div className="flex flex-col gap-2">
      {!!given && <GotList given={given as Given} stepIndex={stepIndex} />}
      {Object.keys(inputs).length > 0 && <Values values={inputs} />}
    </div>
  )
}

/** What a step gave, as kept: each result whole (a table's first rows, files
 * by name and size) and the changes it proposed, record by record. */
function FlowGave({
  source,
  stepId,
  fallback,
}: {
  source: FlowSource
  stepId: string
  fallback: ReactNode
}) {
  const { data, isLoading, error } = useFlow(source, stepId, true)
  if (isLoading) return <Spinner />
  if (!data)
    return error instanceof ApiError && error.status === 410 ? (
      <p className="text-fg-muted">{error.message}</p>
    ) : (
      <>{fallback}</>
    )
  const gave = gaveOfFlow(data)
  const kinds = kindsOf(data.outputs)
  const sentence = changesSentence(kinds)
  return (
    <div className="flex min-w-0 flex-col gap-2">
      {gave.map((g) => {
        const files = g.kind === 'files' ? filesOf(data.outputs?.[g.name]) : []
        return (
          <div key={g.name} className="flex flex-col gap-1">
            <p className="[overflow-wrap:anywhere]">
              {g.kind === 'value'
                ? `${g.name}: ${g.text}`
                : files.length > 0
                  ? `${g.name}: ${files.join(', ')}`
                  : gaveLine(g)}
            </p>
            {g.kind === 'table' && <GavePreview gave={g} />}
          </div>
        )
      })}
      {sentence && <p>{sentence}</p>}
      {kinds.length > 0 && <ChangesTables kinds={kinds} linkRecords wrap />}
      {gave.length === 0 && kinds.length === 0 && !data.error && fallback}
      {data.error && (
        <p className="whitespace-pre-wrap break-words text-danger">
          {data.error}
        </p>
      )}
      {data.names_only ? (
        <p className="text-fg-muted">Too big to keep: names only.</p>
      ) : (
        data.clipped && <p className="text-fg-muted">Trimmed to fit.</p>
      )}
    </div>
  )
}

/** What else a step's program left in its outputs, by key: folded under
 * Raw. */
function FlowRaw({ source, stepId }: { source: FlowSource; stepId: string }) {
  const { data } = useFlow(source, stepId, true)
  const outputs = data ? rawOutputs(data) : {}
  if (Object.keys(outputs).length === 0) return null
  return (
    <Disclosure summary="Raw">
      <div className="px-3 py-2 text-xs">
        <Values values={outputs} />
      </div>
    </Disclosure>
  )
}

/** The line between two steps: what the first passed to the next (its
 * results, files by name and size, the changes it proposed). From what the
 * run counted until the step's own record is read. */
function Handoff({
  source,
  st,
  to,
  fetch,
}: {
  source: FlowSource | null
  st: RunStepDetail
  /** The next step's name. */
  to: string
  fetch: boolean
}) {
  const { data } = useFlow(source, st.step_id, fetch)
  const parts: string[] = []
  if (data) {
    for (const g of gaveOfFlow(data)) {
      const files = g.kind === 'files' ? filesOf(data.outputs?.[g.name]) : []
      parts.push(
        files.length > 0
          ? `${g.name}: ${files.slice(0, SHOWN).join(', ')}${
              files.length > SHOWN ? ` +${files.length - SHOWN} more` : ''
            }`
          : gaveLine(g),
      )
    }
  } else if (st.gave?.some((g) => g.items > 0)) {
    for (const g of st.gave)
      if (g.items > 0)
        parts.push(
          `${g.name} (${g.items.toLocaleString()}${
            g.records > 1 ? ` from ${plural(g.records, 'record')}` : ''
          })`,
        )
  } else if (st.outputs) {
    for (const g of gaveOf({ outputs: st.outputs } as StepExecution))
      parts.push(gaveLine(g))
  }
  const sentence = changesSentence(kindsOf(data?.outputs ?? st.outputs ?? null))
  if (parts.length === 0 && !sentence) return <Connector />
  return (
    <div
      aria-label="Passed on"
      className="flex items-center gap-2 py-1.5 pl-3 text-xs text-fg-muted"
    >
      <ArrowDown size={16} className="shrink-0 text-fg-subtle" />
      <span className="min-w-0 [overflow-wrap:anywhere]">
        {[parts.length > 0 && `Passed ${parts.join(', ')}`, sentence]
          .filter(Boolean)
          .join(' · ')}{' '}
        to {to}
      </span>
    </div>
  )
}

/** A log; `focus` (a setup command) scrolls to and marks the line where it
 * starts. */
function LogLines({ lines, focus }: { lines: string[]; focus: string | null }) {
  let at = -1
  if (focus) {
    at = lines.findIndex((l) => l.includes(focus))
    if (at < 0) at = lines.findIndex((l) => /^\s*(\[step\]\s*)?Setup/i.test(l))
  }
  return (
    <pre className="max-h-80 overflow-auto rounded bg-canvas-inset p-2 font-mono whitespace-pre-wrap [overflow-wrap:anywhere]">
      {lines.map((l, k) => (
        <div
          key={k}
          ref={
            k === at
              ? (el) => el?.scrollIntoView?.({ block: 'nearest' })
              : undefined
          }
          className={k === at ? 'bg-attention-subtle' : undefined}
        >
          {l || ' '}
        </div>
      ))}
    </pre>
  )
}

function Connector() {
  return (
    <div aria-hidden className="flex justify-center py-1.5">
      <ArrowDown size={16} className="text-fg-subtle" />
    </div>
  )
}

/** One stage of a run: Setting up, Running, Save changes. */
function Stage({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <h3 className="text-xs font-medium uppercase tracking-wide text-fg-muted">
        {title}
      </h3>
      {children}
    </section>
  )
}

const envOf = (st: RunStepDetail) => st.environment ?? {}
const imageOf = (st: RunStepDetail) =>
  st.built?.image ?? envOf(st).image ?? null
const hasEnv = (st: RunStepDetail) =>
  !!st.built || Object.keys(envOf(st)).length > 0

/** How a step got ready: "Waited 3s for a runner · prepared in 41s: …". */
function readyText(st: RunStepDetail) {
  const breakdown = st.built ? preparedText(st.built) : ''
  const before = beforeText(
    breakdown ? { waited_seconds: st.waited_seconds } : st,
  )
  return [before, breakdown && breakdown[0].toLowerCase() + breakdown.slice(1)]
    .filter(Boolean)
    .join(' · ')
}

/** One environment: how it was made, and what its setup commands printed. */
function Environment({ st }: { st: RunStepDetail }) {
  const [focus, setFocus] = useState<string | null>(null)
  const setup = st.setup_log ?? []
  return (
    <div className="flex flex-col gap-2">
      <StepBuilt
        built={st.built}
        facts={envOf(st)}
        seconds={st.duration_seconds}
        onSetupLog={setup.length > 0 ? setFocus : undefined}
      />
      {setup.length > 0 && (
        <section aria-label="Setup output" className="flex flex-col gap-1">
          <h4 className="text-xs font-semibold uppercase text-fg-subtle">
            Output
          </h4>
          <div className="rounded border border-border px-3 py-2">
            <LogLines lines={setup} focus={focus || null} />
          </div>
        </section>
      )}
    </div>
  )
}

/** Before any step: the environment the run's program steps ran in (the
 * image, the sandbox, the cache, each setup command with its time, exit code
 * and output), a step in an image of its own, and what the runner did on the
 * way (cache restored, sandbox reused). Shown once. */
function SettingUp({
  steps,
  label,
}: {
  steps: RunStepDetail[]
  /** "Step 2 (Covers)". */
  label: (st: RunStepDetail) => string
}) {
  const shared = steps.find(hasEnv)
  const notes = steps.some((st) => (st.notes?.length ?? 0) > 0)
  if (!shared && !notes) return null
  const image = shared ? imageOf(shared) : null
  return (
    <Stage title="Setting up">
      <Disclosure
        summary={
          <span className="flex flex-wrap gap-x-3">
            <span>{GLOSSARY.environment}</span>
            {image && (
              <span className="font-mono text-xs text-fg-muted">{image}</span>
            )}
            {shared && (
              <span className="text-xs text-fg-muted">{readyText(shared)}</span>
            )}
          </span>
        }
      >
        <div className="px-3 py-2">
          <SetupBody steps={steps} label={label} />
        </div>
      </Disclosure>
    </Stage>
  )
}

/** What setting up the environment came to: how each environment was made
 * (image, each setup command with its time, exit code and output, the runner
 * and its limits) and what the runner did on the way. */
function SetupBody({
  steps,
  label,
  head = false,
}: {
  steps: RunStepDetail[]
  label: (st: RunStepDetail) => string
  /** Say the image and how it got ready too. */
  head?: boolean
}) {
  const inEnv = steps.filter(hasEnv)
  const shared = inEnv[0]
  const notes = steps.flatMap((st) => (st.notes ?? []).map((n) => ({ st, n })))
  const image = shared ? imageOf(shared) : null
  const others = inEnv.filter(
    (st) => st !== shared && imageOf(st) !== image && !!imageOf(st),
  )
  const several = new Set(notes.map((x) => x.st)).size > 1
  return (
    <div className="flex flex-col gap-3 text-xs">
      {shared && (
        <>
          {head && image && <p className="font-mono text-fg-muted">{image}</p>}
          {head && readyText(shared) && (
            <p className="text-fg-muted">{readyText(shared)}</p>
          )}
          <Environment st={shared} />
        </>
      )}
      {others.map((st) => (
        <section
          key={st.step_id}
          aria-label={`${label(st)} environment`}
          className="flex flex-col gap-1 border-t border-border-muted pt-2"
        >
          <p className="font-medium">
            {label(st)}: <span className="font-mono">{imageOf(st)}</span>
          </p>
          <Environment st={st} />
        </section>
      ))}
      {notes.length > 0 && (
        <ul
          aria-label="Runner notes"
          className="flex flex-col gap-0.5 border-t border-border-muted pt-2 text-fg-muted"
        >
          {notes.map(({ st, n }, k) => (
            <li key={k}>
              {several && `${label(st)}: `}
              {n}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** The Set up environment pane of a run's page. */
export function SetupDetail({ steps }: { steps: RunStepDetail[] }) {
  const label = (st: RunStepDetail) => st.name || stepName(st.step_id)
  return <SetupBody steps={steps} label={label} head />
}

/** A run's steps in three stages: Setting up (once, before any step), Running
 * (each step its own block, one line until opened: name, status, time and
 * what went in and out; opened: what it got above what it gave, its problems
 * and its own log; between two steps a line says what passed from one to the
 * next), and Save changes (what was saved, per kind and field, and what was
 * not allowed or already so; a trial: Would save). The same for a run and for a trial
 * (`flowOf`). */
export default function RunSteps({
  steps,
  stem,
  runId,
  details = true,
  record,
  flowKept = true,
  fields = [],
  flowOf,
  notices = {},
  gotExtra,
  save,
  trial = false,
  only,
}: {
  steps: RunStepDetail[]
  /** The workflow, when it is still in the library. */
  stem?: string
  runId?: string
  /** Whether the caller may see what a step saved and left out, by name. */
  details?: boolean
  /** A record picked in the records table: show each step on it. */
  record?: string | null
  /** Whether what each step took in and gave per record is still kept. */
  flowKept?: boolean
  /** The fields the run set, named under Save to record. */
  fields?: string[]
  /** What each step took in and gave, when it is at hand (a trial). */
  flowOf?: (stepId: string) => Flow | null
  /** A line to say on a step (a warning about it), by step id. */
  notices?: Record<string, ReactNode>
  /** More to show under what a step got. */
  gotExtra?: (stepId: string) => ReactNode
  /** The save stage: per kind and field, saved, not allowed and unchanged. */
  save?: SaveStage | null
  /** A test: the save is what a run *would* save. */
  trial?: boolean
  /** Show only this step, opened, its log following as it grows (a run
   * page's pane). */
  only?: string
}) {
  const { data: detail } = useWorkflow(stem ?? '')
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const list = <T,>(x: T[] | undefined): T[] => (Array.isArray(x) ? x : [])
  const plugins = list(useSteps().data)
  const schemas = list(useSchemas().data)
  const collections = list(useCollections().data)
  const content = detail?.content
  const read = content ? readDraft(content) : null
  const draft = read?.ok ? read.draft : null
  const takesFiles =
    !!draft?.steps.some(
      (s) =>
        s.plugin.startsWith('civex.files') &&
        (s.config.source ?? 'run') === 'run',
    ) || steps.some((s) => s.got?.some((g) => g.name === CHOSEN))
  const start = takesFiles ? 'the upload' : 'the record'
  const ownOf = (st: RunStepDetail) => {
    const index = draft?.steps.findIndex((s) => s.id === st.step_id) ?? -1
    return { index, own: index >= 0 ? draft!.steps[index] : undefined }
  }
  const pluginOf = (st: RunStepDetail) => st.plugin ?? ownOf(st).own?.plugin
  const running = steps.filter((st) => pluginOf(st) !== APPLY_STEP)
  const saving = steps.filter((st) => pluginOf(st) === APPLY_STEP)
  // "From step N" counts the steps shown under Running.
  const at = (id: string) => running.findIndex((s) => s.step_id === id)
  const nameOf = (st: RunStepDetail) => {
    const named = (ownOf(st).own as { name?: string } | undefined)?.name
    return (
      named ||
      (pluginOf(st) === APPLY_STEP
        ? GLOSSARY.saveToRecord
        : stepName(st.step_id))
    )
  }
  const label = (st: RunStepDetail) => {
    const i = at(st.step_id)
    return i >= 0 ? `Step ${i + 1} (${nameOf(st)})` : nameOf(st)
  }
  const source: FlowSource | null = flowOf
    ? { kind: 'inline', of: flowOf }
    : runId && details && flowKept
      ? { kind: 'run', runId, record }
      : null
  const perRecord = !!record && source?.kind === 'run'
  const sharedImage = (() => {
    const first = steps.find(hasEnv)
    return first ? imageOf(first) : null
  })()
  const anyEnv = steps.some(hasEnv)

  /** ["8 files from the upload", "8 rows from step 1 (Files)"]. */
  const gotLines = (st: RunStepDetail, own: DraftStep | undefined) =>
    (st.got ?? []).map((g) => {
      const unit = UNITS[g.name]
      const what =
        g.count == null
          ? g.name
          : unit
            ? plural(g.count, unit)
            : `${g.name} (${g.count.toLocaleString()})`
      if (g.name === CHOSEN) return `${what} from ${start}`
      const ref = own?.inputs?.[g.name]
      const fromId =
        typeof ref === 'string' && ref.includes('.')
          ? ref.split('.')[0]
          : st.depends_on?.length === 1
            ? st.depends_on[0]
            : null
      const i = fromId ? at(fromId) : -1
      return i >= 0 ? `${what} from step ${i + 1} (${stepName(fromId!)})` : what
    })

  /** "50 records in · 38 changed": the step's line before it is opened. */
  const phrase = (st: RunStepDetail, apply: boolean) => {
    const r = st.records ?? {}
    const total = Object.values(r).reduce((a, b) => a + b, 0)
    const parts = [
      total > 1 && `${total.toLocaleString()} records in`,
      r.failed && `${r.failed.toLocaleString()} failed`,
      st.saved && savedText(st.saved, apply),
      ...(st.gave ?? [])
        .filter((g) => g.items > 0)
        .slice(0, 2)
        .map((g) => `${g.name} (${g.items.toLocaleString()})`),
    ]
    return parts.filter(Boolean).join(' · ')
  }

  if (steps.length === 0) return null
  const saveTitle = trial ? 'Would save' : 'Save changes'

  const block = (st: RunStepDetail, number: number | null) => {
    const { index, own } = ownOf(st)
    const pluginId = pluginOf(st)
    const apply = pluginId === APPLY_STEP
    const plugin = plugins.find((p) => p.id === pluginId)
    const name = nameOf(st)
    const region = number != null ? `Step ${number}` : name
    const badge = (
      <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-canvas-subtle text-xs font-medium">
        {number ?? '✓'}
      </span>
    )
    if (st.status === 'skipped')
      return (
        <section
          aria-label={region}
          className="flex items-center gap-3 rounded-md border border-dashed border-border px-4 py-2 text-sm text-fg-muted"
        >
          {badge}
          <span>{name}</span>
          <span className="ml-auto">{stepStatusLabel(st.status)}</span>
        </section>
      )
    const isOpen =
      !!only || (open[st.step_id] ?? (st.status === 'failed' || perRecord))
    const line = phrase(st, apply)
    const time =
      st.duration_seconds > 0 ? formatElapsed(st.duration_seconds * 1000) : ''
    const log = st.log ?? []
    const got = gotLines(st, own)
    const problems = details ? (st.problems ?? []) : []
    const records = details ? savedRecords(st.outputs) : []
    const gaveHere =
      details && st.outputs
        ? gaveOf({ outputs: st.outputs } as StepExecution)
        : []
    const gaveRun = (st.gave ?? []).filter((g) => g.items > 0)
    const image = imageOf(st)
    const ownImage = hasEnv(st) && !!image && image !== sharedImage
    const onServer =
      !hasEnv(st) && anyEnv && !!pluginId && pluginId !== PROGRAM_STEP
    const ready = hasEnv(st) ? readyText(st) : ''
    // A step still going shows its log; what it got and gave once it ends.
    const quiet = !!only && (st.status === 'running' || st.status === 'pending')
    const runGot =
      got.length > 0 ? (
        <ul className="flex flex-col gap-0.5">
          {got.map((g) => (
            <li key={g}>{g}</li>
          ))}
        </ul>
      ) : (
        <p className="text-fg-muted">—</p>
      )
    const runGave =
      gaveRun.length > 0 ? (
        gaveRun.map((g) => (
          <p key={g.name}>
            {g.name}
            <span className="text-fg-muted">
              {' '}
              · {g.items.toLocaleString()} from {plural(g.records, 'record')}
            </span>
          </p>
        ))
      ) : gaveHere.length > 0 ? (
        gaveHere.map((g) => <p key={g.name}>{gaveLine(g)}</p>)
      ) : !st.saved && records.length === 0 ? (
        <p className="text-fg-muted">—</p>
      ) : null
    return (
      <section
        aria-label={region}
        className={
          only
            ? 'flex flex-col text-sm'
            : 'flex flex-col rounded-md border border-border bg-canvas text-sm'
        }
      >
        {!only && (
          <h4>
            {/* eslint-disable-next-line no-restricted-syntax -- a step's whole line opens it */}
            <button
              type="button"
              aria-expanded={isOpen}
              onClick={() => setOpen((o) => ({ ...o, [st.step_id]: !isOpen }))}
              className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-left"
            >
              {badge}
              <span className="font-medium">{name}</span>
              <Badge variant={VARIANT[st.status] ?? 'default'}>
                {stepStatusLabel(st.status)}
              </Badge>
              {line && <span className="text-xs text-fg-muted">{line}</span>}
              {time && (
                <span className="ml-auto text-xs text-fg-muted">{time}</span>
              )}
            </button>
          </h4>
        )}
        {only && line && st.status !== 'running' && (
          <p className="text-xs text-fg-muted">{line}</p>
        )}
        {notices[st.step_id] && (
          <p
            role="note"
            className="mx-4 mb-2 rounded border border-attention-muted bg-attention-subtle px-2 py-1 text-xs"
          >
            {notices[st.step_id]}
          </p>
        )}
        {isOpen && (
          <div
            className={
              only
                ? 'flex flex-col gap-3'
                : 'flex flex-col gap-3 border-t border-border-muted px-4 py-3'
            }
          >
            {(own || (plugin && plugin.name !== name)) && (
              <div className="text-xs text-fg-muted">
                {own ? (
                  <StepSays
                    step={own}
                    index={index}
                    steps={draft!.steps}
                    inputs={draft!.inputs}
                    plugins={plugins}
                    ctx={{
                      schema: draft!.schema,
                      config: own.config,
                      settings: settingsOf(plugin),
                      schemas,
                      collections,
                      takesFiles,
                    }}
                  />
                ) : (
                  plugin?.name
                )}
              </div>
            )}
            {(ownImage || onServer || ready) && (
              <p className="text-xs text-fg-muted">
                {ownImage && (
                  <>
                    This step: <span className="font-mono">{image}</span>
                    {ready && ' · '}
                  </>
                )}
                {onServer && 'Runs on the server.'}
                {ready}
              </p>
            )}
            {!quiet && (
              <>
                <div className="flex min-w-0 flex-col gap-1">
                  <Label>{perRecord ? 'Got on this record' : 'Got'}</Label>
                  {source ? (
                    <FlowGot
                      source={source}
                      stepId={st.step_id}
                      stepIndex={at}
                      fallback={runGot}
                    />
                  ) : (
                    runGot
                  )}
                  {gotExtra?.(st.step_id)}
                </div>
                <div className="flex min-w-0 flex-col gap-1">
                  <Label>{perRecord ? 'Gave on this record' : 'Gave'}</Label>
                  {st.saved && (
                    <p
                      aria-label={apply ? 'Saved' : 'Proposed'}
                      className="font-medium"
                    >
                      {savedText(st.saved, apply)}
                    </p>
                  )}
                  {apply && fields.length > 0 && (
                    <p className="flex flex-wrap items-baseline gap-x-1 text-fg-muted">
                      <span>{plural(fields.length, 'field')}:</span>
                      <More
                        items={fields}
                        render={(f, k) => (
                          <span key={f}>
                            {f}
                            {k < fields.length - 1 ? ',' : ''}
                          </span>
                        )}
                      />
                    </p>
                  )}
                  {source ? (
                    <FlowGave
                      source={source}
                      stepId={st.step_id}
                      fallback={runGave}
                    />
                  ) : (
                    runGave
                  )}
                  {records.length > 0 && (
                    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                      <More
                        items={records}
                        render={(r) => <RecordLink key={r.id} id={r.id} />}
                      />
                    </p>
                  )}
                  {st.stories_partial && (
                    <p className="text-xs text-fg-muted">
                      Counted from the first records.
                    </p>
                  )}
                </div>
              </>
            )}
            {((st.error && !perRecord) || problems.length > 0) && (
              <div
                aria-label="Problems"
                className="flex flex-col gap-1 rounded-md border border-attention-muted bg-attention-subtle px-3 py-2"
              >
                {st.error && !perRecord && (
                  <p className="whitespace-pre-wrap break-words text-danger">
                    {st.error}
                  </p>
                )}
                {problems.length > 0 && (
                  <ul aria-label="Not saved" className="flex flex-col gap-1">
                    {problems.map((p) => (
                      <ProblemLine
                        key={p.reason}
                        problem={p}
                        unit={st.saved?.unit ?? 'row'}
                      />
                    ))}
                  </ul>
                )}
              </div>
            )}
            {only ? (
              <div className="flex min-w-0 flex-col gap-1">
                <Label>Log</Label>
                <LiveLog
                  lines={log}
                  empty={
                    st.status === 'running'
                      ? 'Waiting for output…'
                      : st.status === 'pending'
                        ? 'Not started.'
                        : 'Nothing printed.'
                  }
                />
              </div>
            ) : (
              log.length > 0 && (
                <Disclosure summary="Log" defaultOpen={st.status === 'failed'}>
                  <div className="px-3 py-2 text-xs">
                    <LogLines lines={log} focus={null} />
                  </div>
                </Disclosure>
              )
            )}
            {source && <FlowRaw source={source} stepId={st.step_id} />}
          </div>
        )}
      </section>
    )
  }

  if (only) {
    const st = steps.find((s) => s.step_id === only)
    if (!st) return null
    const i = at(st.step_id)
    return block(st, i >= 0 ? i + 1 : null)
  }

  // A step's record is read for the line under it once it is opened, or at
  // once when it is small (one record).
  const small = (st: RunStepDetail) =>
    Object.values(st.records ?? {}).reduce((a, b) => a + b, 0) <= 1
  return (
    <div className="flex flex-col gap-4">
      <SettingUp steps={steps} label={label} />
      {running.length > 0 && (
        <Stage title="Running">
          <ol aria-label="Steps" className="flex flex-col">
            {running.map((st, i) => {
              const next = running[i + 1] ?? saving[0]
              return (
                <li key={st.step_id} className="flex flex-col">
                  {block(st, i + 1)}
                  {next && (
                    <Handoff
                      source={source}
                      st={st}
                      to={running[i + 1] ? nameOf(next) : saveTitle}
                      fetch={!!open[st.step_id] || small(st)}
                    />
                  )}
                </li>
              )
            })}
          </ol>
        </Stage>
      )}
      {(saving.length > 0 || save) && (
        <Stage title={saveTitle}>
          {saving.map((st) => (
            <div key={st.step_id}>{block(st, null)}</div>
          ))}
          {save && <SaveRows stage={save} trial={trial} />}
        </Stage>
      )}
    </div>
  )
}
