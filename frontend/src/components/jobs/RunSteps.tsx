import { useState } from 'react'
import { Badge, Disclosure } from '../ui'
import type {
  RunStepDetail,
  RunStepProblem,
  StepExecution,
} from '../../api/workflows'
import { useWorkflow } from '../../hooks/useWorkflows'
import { useSteps } from '../../hooks/useSteps'
import { useSchemas } from '../../hooks/useSchemas'
import { useCollections } from '../../hooks/useCollections'
import { readDraft, type DraftStep } from '../../utils/workflowModel'
import { flowOf, stepName } from '../../utils/workflowFlow'
import { settingsOf } from '../../utils/pluginSettings'
import { displayLabel } from '../../utils/naming'
import { stepStatusLabel } from '../../utils/glossary'
import { formatElapsed } from '../../pages/hostedRuns'
import { StepSays } from '../workflows/builder/StepSays'
import { StepFlow, type FlowFocus } from '../workflows/builder/StepFlow'
import { StepGave } from '../workflows/builder/StepGave'
import { RecordLink } from '../records/RecordLink'
import StepEnvironment from './StepEnvironment'
import { StepGaveFor, beforeText, recordsText } from './RunStepLog'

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
/** Records named under a saving step, before "and N more". */
const SHOWN_RECORDS = 5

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
      <span className="text-attention">
        {plural(problem.count, unit)} not saved:
      </span>{' '}
      {problem.reason}
      {shown.length > 0 && (
        <span className="text-fg-muted">
          {' '}
          · e.g. {shown.join(', ')}
          {more > 0 && ` (and ${more.toLocaleString()} more)`}
        </span>
      )}
    </li>
  )
}

/** "8 created · 3 unchanged · 8 not for this step". */
function savedText(saved: NonNullable<RunStepDetail['saved']>): string {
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

/** Each step of a run as a card, the way the workflow's builder draws it:
 * what it does (in its own sentence), what it got and from where, what it
 * saved (with its records) and why it left anything out, then what it passed
 * on; its printed lines behind "Full log". The run's steps are the spine; the
 * workflow as it is now only adds the sentence and the chips, so a step it no
 * longer has still shows. With `runId`, a step with no kept outputs (a host's
 * run) reads what it gave when its log is opened. */
export default function RunSteps({
  steps,
  stem,
  runId,
  details = true,
}: {
  steps: RunStepDetail[]
  /** The workflow, when it is still in the library. */
  stem?: string
  runId?: string
  /** Whether the caller may see what a step saved and left out, by name. */
  details?: boolean
}) {
  const { data: detail } = useWorkflow(stem ?? '')
  const list = <T,>(x: T[] | undefined): T[] => (Array.isArray(x) ? x : [])
  const plugins = list(useSteps().data)
  const schemas = list(useSchemas().data)
  const collections = list(useCollections().data)
  const [focus, setFocus] = useState<FlowFocus | null>(null)
  const content = detail?.content
  const read = content ? readDraft(content) : null
  const draft = read?.ok ? read.draft : null
  const flows = draft ? flowOf(draft, plugins, []) : []
  // A Files step set to "chosen when the workflow is run" asks for files.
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

  /** "8 files from the upload", "8 files from step 1 (Files)". */
  const gotText = (st: RunStepDetail, own: DraftStep | undefined) =>
    (st.got ?? [])
      .map((g) => {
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
        // Where it came from only when the step's own wiring says so.
        return i >= 0
          ? `${what} from step ${i + 1} (${stepName(fromId!)})`
          : what
      })
      .join(' · ')

  if (steps.length === 0) return null
  return (
    <ol aria-label="Steps" className="mb-3 flex flex-col">
      {steps.map((st, i) => {
        const index = draft?.steps.findIndex((s) => s.id === st.step_id) ?? -1
        const own = index >= 0 ? draft!.steps[index] : undefined
        const flow = index >= 0 ? flows[index] : undefined
        const log = st.log ?? []
        const notes = st.notes ?? []
        const env = st.environment ?? {}
        const counts = recordsText(st.records)
        const before = beforeText(st)
        const got = gotText(st, own)
        const problems = details ? (st.problems ?? []) : []
        const records = details ? savedRecords(st.outputs) : []
        const exec: StepExecution | null =
          details && st.outputs
            ? ({
                step_id: st.step_id,
                plugin: st.plugin ?? '',
                status:
                  st.status === 'success' || st.status === 'completed'
                    ? 'success'
                    : 'failed',
                inputs: {},
                outputs: st.outputs,
                duration_seconds: st.duration_seconds,
              } as StepExecution)
            : null
        const hasLog = log.length > 0 || notes.length > 0
        const kind = kindOf(own)
        return (
          <li key={st.step_id} className="flex flex-col">
            <section
              aria-label={`Step ${i + 1}`}
              className="flex flex-col gap-2 rounded-md border border-border bg-canvas px-4 py-3 text-sm"
            >
              <header className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-2">
                  <span className="text-fg-muted">{i + 1}</span>
                  <span className="font-medium">{stepName(st.step_id)}</span>
                </span>
                <span className="flex flex-wrap items-center gap-2 text-fg-muted">
                  {counts && <span>{counts}</span>}
                  {before && <span>{before}</span>}
                  {st.duration_seconds > 0 && (
                    <span>{formatElapsed(st.duration_seconds * 1000)}</span>
                  )}
                  <Badge variant={VARIANT[st.status] ?? 'default'}>
                    {stepStatusLabel(st.status)}
                  </Badge>
                </span>
              </header>
              {own && (
                <StepSays
                  step={own}
                  index={index}
                  steps={draft!.steps}
                  inputs={draft!.inputs}
                  plugins={plugins}
                  ctx={{
                    schema: draft!.schema,
                    config: own.config,
                    settings: settingsOf(
                      plugins.find((p) => p.id === own.plugin),
                    ),
                    schemas,
                    collections,
                    takesFiles,
                  }}
                />
              )}
              {got && <p className="text-fg-muted">Got {got}</p>}
              {own && flow && (
                <StepFlow
                  step={own.id}
                  flow={flow}
                  flows={flows}
                  steps={draft!.steps}
                  focus={focus}
                  onFocus={setFocus}
                  start={start}
                />
              )}
              {st.error && (
                <p className="whitespace-pre-wrap break-words text-danger">
                  {st.error}
                </p>
              )}
              {st.saved && <p aria-label="Saved">{savedText(st.saved)}</p>}
              {records.length > 0 && (
                <p className="flex flex-wrap items-center gap-x-2 text-xs">
                  {records.slice(0, SHOWN_RECORDS).map((r) => (
                    <RecordLink key={r.id} id={r.id} />
                  ))}
                  {records.length > SHOWN_RECORDS && (
                    <span className="text-fg-muted">
                      and {(records.length - SHOWN_RECORDS).toLocaleString()}{' '}
                      more
                    </span>
                  )}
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
              {(hasLog || (!exec && runId && st.status !== 'skipped')) && (
                <Disclosure summary="Full log">
                  <div className="flex flex-col gap-3 px-1 py-2 text-xs">
                    {!exec && runId && st.status !== 'skipped' && (
                      <StepGaveFor runId={runId} stepId={st.step_id} />
                    )}
                    {notes.length > 0 && (
                      <ul className="text-fg-muted">
                        {notes.map((n, k) => (
                          <li key={k}>{n}</li>
                        ))}
                      </ul>
                    )}
                    {log.length > 0 && (
                      <pre className="max-h-80 overflow-auto rounded border border-border bg-canvas-inset p-2 font-mono">
                        {log.join('\n')}
                      </pre>
                    )}
                    {Object.keys(env).length > 0 && (
                      <StepEnvironment environment={env} />
                    )}
                  </div>
                </Disclosure>
              )}
            </section>
            {exec && i < steps.length - 1 ? (
              <StepGave
                ran={{ exec, key: '', at: 0 }}
                stale={false}
                saves={st.saved ? (kind ?? 'record') : undefined}
                done
              />
            ) : (
              i < steps.length - 1 && <div className="h-2" />
            )}
          </li>
        )
      })}
    </ol>
  )
}
