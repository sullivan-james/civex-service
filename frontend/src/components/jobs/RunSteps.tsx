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
import { stepName } from '../../utils/workflowFlow'
import { settingsOf } from '../../utils/pluginSettings'
import { displayLabel } from '../../utils/naming'
import { GLOSSARY, stepStatusLabel } from '../../utils/glossary'
import { gaveLine, gaveOf } from '../../utils/stepGave'
import { formatElapsed } from '../../pages/hostedRuns'
import { StepSays } from '../workflows/builder/StepSays'
import { StepGave, GavePreview } from '../workflows/builder/StepGave'
import { RecordLink } from '../records/RecordLink'
import StepBuilt from './StepBuilt'
import { preparedText } from '../../utils/stepBuilt'
import { beforeText, recordsText } from './RunStepLog'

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
        <span className="block font-mono text-xs text-fg-muted">
          e.g. {shown.join(', ')}
          {more > 0 && ` (and ${more.toLocaleString()} more)`}
        </span>
      )}
    </li>
  )
}

/** "Saved 25 records (3 new)" for Save to record; else
 * "8 created · 3 unchanged". */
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
    saved.created && `${saved.created.toLocaleString()} created`,
    saved.updated && `${saved.updated.toLocaleString()} updated`,
    saved.unchanged && `${saved.unchanged.toLocaleString()} unchanged`,
    saved.not_saved && `${saved.not_saved.toLocaleString()} not saved`,
    saved.not_for_step &&
      `${plural(saved.not_for_step, saved.unit)} not for this step`,
  ].filter(Boolean)
  return parts.length ? parts.join(' · ') : 'Nothing saved'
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

/** A value as one short line: a file by name, size and type. */
function shortValue(v: unknown): string {
  if (v === null || v === undefined) return '—'
  if (Array.isArray(v)) return plural(v.length, 'item')
  if (typeof v === 'object') {
    const f = v as { file?: string; size?: number; type?: string }
    if (typeof f.file === 'string')
      return [f.file, f.size != null && `${f.size.toLocaleString()} B`, f.type]
        .filter(Boolean)
        .join(' · ')
    return plural(Object.keys(v).length, 'value')
  }
  const s = String(v)
  return s.length > 80 ? `${s.slice(0, 80)}…` : s
}

function Values({ values }: { values: Record<string, unknown> }) {
  const rows = Object.entries(values)
  if (rows.length === 0) return <p className="text-fg-muted">—</p>
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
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

const ArrowCol = () => (
  <span aria-hidden className="text-fg-subtle">
    →
  </span>
)

const Label = ({ children }: { children: ReactNode }) => (
  <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-fg-muted">
    {children}
  </h4>
)

/** What one step took in and gave on one record, as the host kept it. */
function RecordFlow({
  runId,
  stepId,
  record,
}: {
  runId: string
  stepId: string
  record: string
}) {
  const { data, error, isLoading } = useQuery({
    queryKey: ['run-step', runId, stepId, record],
    queryFn: () => runsApi.step(runId, stepId, record),
    staleTime: 60_000,
    retry: false,
  })
  if (isLoading)
    return (
      <div className="col-span-3">
        <Spinner />
      </div>
    )
  if (error || !data)
    return (
      <p className="col-span-3 text-fg-muted">
        {error instanceof ApiError && error.status === 410
          ? error.message
          : 'Nothing kept for this record.'}
      </p>
    )
  const gave = gaveOf(data)
  const rest = Object.fromEntries(
    Object.entries(data.outputs ?? {}).filter(
      ([k]) => !gave.some((g) => g.name === k),
    ),
  )
  return (
    <>
      <div className="min-w-0">
        <Values values={data.inputs ?? {}} />
      </div>
      <ArrowCol />
      <div className="flex min-w-0 flex-col gap-2">
        {gave.map((g) => (
          <div key={g.name} className="flex flex-col gap-1">
            <p>{gaveLine(g)}</p>
            <GavePreview gave={g} />
          </div>
        ))}
        {gave.length === 0 && <Values values={rest} />}
        {data.error && (
          <p className="whitespace-pre-wrap break-words text-danger">
            {data.error}
          </p>
        )}
        {data.names_only && (
          <p className="text-fg-muted">Too big to keep: names only.</p>
        )}
        {data.clipped && !data.names_only && (
          <p className="text-fg-muted">Long values cut short.</p>
        )}
      </div>
    </>
  )
}

function Connector() {
  return (
    <div aria-hidden className="flex justify-center py-1.5">
      <ArrowDown size={16} className="text-fg-subtle" />
    </div>
  )
}

/** Each step of a run as a card, all laid out the same: number, name, status
 * and time; what it got on the left and what it gave on the right (for the
 * picked record while the host keeps it, else across the run); one problems
 * box only when it had problems; then Environment and Log, folded. Cards
 * stand in a column joined by arrows. */
export default function RunSteps({
  steps,
  stem,
  runId,
  details = true,
  record,
  flowKept = true,
  fields = [],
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
}) {
  const { data: detail } = useWorkflow(stem ?? '')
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
  const at = (id: string) => steps.findIndex((s) => s.step_id === id)
  const kindOf = (step: DraftStep | undefined) => {
    const name = step?.config?.schema
    if (typeof name !== 'string' || !name) return undefined
    const s = schemas.find((x) => x.name === name)
    return s ? displayLabel(s.name, s.label) : name
  }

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

  if (steps.length === 0) return null
  return (
    <ol aria-label="Steps" className="flex flex-col">
      {steps.map((st, i) => {
        const index = draft?.steps.findIndex((s) => s.id === st.step_id) ?? -1
        const own = index >= 0 ? draft!.steps[index] : undefined
        const pluginId = st.plugin ?? own?.plugin
        const apply = pluginId === APPLY_STEP
        const plugin = plugins.find((p) => p.id === pluginId)
        const named = (own as { name?: string } | undefined)?.name
        const name =
          named || (apply ? GLOSSARY.saveToRecord : stepName(st.step_id))
        const last = i === steps.length - 1
        if (st.status === 'skipped')
          return (
            <li key={st.step_id} className="flex flex-col">
              <section
                aria-label={`Step ${i + 1}`}
                className="flex items-center gap-3 rounded-md border border-dashed border-border px-4 py-2 text-sm text-fg-muted"
              >
                <span className="flex size-6 items-center justify-center rounded-full border border-border text-xs">
                  {i + 1}
                </span>
                <span>{name}</span>
                <span className="ml-auto">{stepStatusLabel(st.status)}</span>
              </section>
              {!last && <Connector />}
            </li>
          )
        const log = st.log ?? []
        const notes = st.notes ?? []
        const got = gotLines(st, own)
        const problems = details ? (st.problems ?? []) : []
        const records = details ? savedRecords(st.outputs) : []
        const exec: StepExecution | null =
          details && st.outputs
            ? ({
                step_id: st.step_id,
                plugin: pluginId ?? '',
                status:
                  st.status === 'success' || st.status === 'completed'
                    ? 'success'
                    : 'failed',
                inputs: {},
                outputs: st.outputs,
                duration_seconds: st.duration_seconds,
              } as StepExecution)
            : null
        const gaveHere = exec ? gaveOf(exec) : []
        const gaveRun = (st.gave ?? []).filter((g) => g.items > 0)
        const perRecord = !!record && !!runId && details && flowKept
        const hasGave =
          !!st.saved ||
          records.length > 0 ||
          gaveHere.length > 0 ||
          gaveRun.length > 0
        const hasBody = perRecord || got.length > 0 || hasGave
        const env = st.environment ?? {}
        const hasEnv = !!st.built || Object.keys(env).length > 0
        const breakdown = st.built ? preparedText(st.built) : ''
        // With the breakdown, it alone says how long getting ready took.
        const before = beforeText(
          breakdown ? { waited_seconds: st.waited_seconds } : st,
        )
        const prepared =
          breakdown && breakdown[0].toLowerCase() + breakdown.slice(1)
        const meta = [
          recordsText(st.records),
          st.duration_seconds > 0
            ? formatElapsed(st.duration_seconds * 1000)
            : '',
        ].filter(Boolean)
        return (
          <li key={st.step_id} className="flex flex-col">
            <section
              aria-label={`Step ${i + 1}`}
              className="flex flex-col gap-3 rounded-md border border-border bg-canvas px-4 py-3 text-sm"
            >
              <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-canvas-subtle text-xs font-medium">
                  {i + 1}
                </span>
                <h3 className="font-medium">{name}</h3>
                {plugin && plugin.name !== name && (
                  <span className="text-xs text-fg-muted">{plugin.name}</span>
                )}
                <Badge variant={VARIANT[st.status] ?? 'default'}>
                  {stepStatusLabel(st.status)}
                </Badge>
                {meta.length > 0 && (
                  <span className="ml-auto text-xs text-fg-muted">
                    {meta.join(' · ')}
                  </span>
                )}
              </header>
              {own && (
                <div className="text-xs text-fg-muted">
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
                </div>
              )}
              {hasBody && (
                <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-start gap-x-4">
                  <Label>Got</Label>
                  <span />
                  <Label>{perRecord ? 'Gave on this record' : 'Gave'}</Label>
                  {perRecord ? (
                    <RecordFlow
                      runId={runId!}
                      stepId={st.step_id}
                      record={record!}
                    />
                  ) : (
                    <>
                      <ul className="flex flex-col gap-0.5">
                        {got.length > 0 ? (
                          got.map((g) => <li key={g}>{g}</li>)
                        ) : (
                          <li className="text-fg-muted">—</li>
                        )}
                      </ul>
                      <ArrowCol />
                      <div className="flex flex-col gap-1">
                        {st.saved && (
                          <p aria-label="Saved" className="font-medium">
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
                        {gaveRun.map((g) => (
                          <p key={g.name}>
                            {g.name}
                            <span className="text-fg-muted">
                              {' '}
                              · {g.items.toLocaleString()} from{' '}
                              {plural(g.records, 'record')}
                            </span>
                          </p>
                        ))}
                        {gaveRun.length === 0 &&
                          gaveHere.map((g) => (
                            <p key={g.name}>{gaveLine(g)}</p>
                          ))}
                        {records.length > 0 && (
                          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                            <More
                              items={records}
                              render={(r) => (
                                <RecordLink key={r.id} id={r.id} />
                              )}
                            />
                          </p>
                        )}
                        {!hasGave && <p className="text-fg-muted">—</p>}
                        {st.stories_partial && (
                          <p className="text-xs text-fg-muted">
                            Counted from the first records.
                          </p>
                        )}
                      </div>
                    </>
                  )}
                </div>
              )}
              {/* On a picked record its own error shows with what it gave. */}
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
              {(hasEnv || before) && (
                <Disclosure
                  summary={
                    <span className="flex flex-wrap gap-x-3">
                      <span>{GLOSSARY.environment}</span>
                      <span className="text-xs text-fg-muted">
                        {[before, prepared].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                  }
                >
                  <div className="px-3 py-2 text-xs">
                    <StepBuilt built={st.built} facts={env} />
                  </div>
                </Disclosure>
              )}
              {(log.length > 0 || notes.length > 0) && (
                <Disclosure summary="Log">
                  <div className="flex flex-col gap-2 px-3 py-2 text-xs">
                    {notes.length > 0 && (
                      <ul className="text-fg-muted">
                        {notes.map((n, k) => (
                          <li key={k}>{n}</li>
                        ))}
                      </ul>
                    )}
                    {log.length > 0 && (
                      <pre className="max-h-80 overflow-auto rounded bg-canvas-inset p-2 font-mono">
                        {log.join('\n')}
                      </pre>
                    )}
                  </div>
                </Disclosure>
              )}
            </section>
            {!last &&
              (exec && gaveHere.length > 0 && !perRecord ? (
                <StepGave
                  ran={{ exec, key: '', at: 0 }}
                  stale={false}
                  saves={st.saved ? (kindOf(own) ?? 'record') : undefined}
                  done
                />
              ) : (
                <Connector />
              ))}
          </li>
        )
      })}
    </ol>
  )
}
