import { useQuery } from '@tanstack/react-query'
import { Badge, Disclosure, Spinner } from '../ui'
import { runsApi } from '../../api/workflows'
import { gaveLine, gaveOf } from '../../utils/stepGave'
import { GavePreview } from '../workflows/builder/StepGave'
import { GLOSSARY, stepStatusLabel } from '../../utils/glossary'
import StepEnvironment from './StepEnvironment'
import { formatElapsed } from '../../pages/hostedRuns'

export interface StepLogEntry {
  step_id: string
  status: string
  duration_seconds: number
  /** What the step printed. */
  log?: string[]
  /** What the host did for it (cache restored, warm sandbox reused). */
  notes?: string[]
  /** What it ran in. */
  environment?: Record<string, string>
  /** Why it failed. */
  error?: string | null
  /** On many records: how many it ended in each status. */
  records?: Record<string, number>
  /** A host's runs: how long it waited for a runner, and how long getting it
   * ready took; neither is in `duration_seconds`. */
  waited_seconds?: number | null
  prepared_seconds?: number | null
}

/** "waited 40 s for a runner · prepared in 12 s", or '' when neither took a
 * second. */
export function beforeText(
  st: Pick<StepLogEntry, 'waited_seconds' | 'prepared_seconds'>,
) {
  const parts = []
  if ((st.waited_seconds ?? 0) >= 1)
    parts.push(
      `waited ${formatElapsed(st.waited_seconds! * 1000)} for a runner`,
    )
  if ((st.prepared_seconds ?? 0) >= 1)
    parts.push(`prepared in ${formatElapsed(st.prepared_seconds! * 1000)}`)
  return parts.join(' · ')
}

const plural = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`

/** "118 records · 2 failed": how a step went on a run's records. */
export function recordsText(records: Record<string, number> | undefined) {
  if (!records) return ''
  const total = Object.values(records).reduce((a, b) => a + b, 0)
  if (total <= 1) return ''
  const parts = [plural(total, 'record')]
  if (records.failed) parts.push(`${records.failed.toLocaleString()} failed`)
  if (records.skipped) parts.push(`${records.skipped.toLocaleString()} skipped`)
  return parts.join(' · ')
}

/** What one step gave, read when it is opened (on many records, a failed
 * one's). */
export function StepGaveFor({
  runId,
  stepId,
}: {
  runId: string
  stepId: string
}) {
  const { data, error, isLoading } = useQuery({
    queryKey: ['run-step', runId, stepId],
    queryFn: () => runsApi.step(runId, stepId),
    staleTime: Infinity,
  })
  if (isLoading) return <Spinner />
  if (error || !data) return null
  const gave = gaveOf(data)
  if (gave.length === 0) return null
  return (
    <div>
      <h3 className="mb-1 font-medium text-fg-muted">
        Gave{data.record_id ? ' (one record)' : ''}
      </h3>
      <div className="flex flex-col gap-2">
        {gave.map((g) => (
          <div key={g.name}>
            <p className="mb-1">{gaveLine(g)}</p>
            <GavePreview gave={g} />
          </div>
        ))}
      </div>
    </div>
  )
}

const VARIANT: Record<string, 'success' | 'danger' | 'accent' | 'default'> = {
  completed: 'success',
  success: 'success',
  failed: 'danger',
  running: 'accent',
}

/** Each step of a run with its own output, and the host's lines for it, so
 * what an install printed is on the run's page; with `runId`, what it gave
 * (read when opened) and on how many records it went how. A step that failed
 * opens by itself. */
export default function RunStepLog({
  steps,
  runId,
}: {
  steps: StepLogEntry[]
  /** With it, an opened step shows what it gave. */
  runId?: string
}) {
  if (steps.length === 0) return null
  return (
    <section aria-label="Steps" className="mb-3 flex flex-col gap-2">
      {steps.map((st) => {
        const log = st.log ?? []
        const notes = st.notes ?? []
        const has = log.length > 0 || notes.length > 0 || !!st.error
        const env = st.environment ?? {}
        const counts = recordsText(st.records)
        const before = beforeText(st)
        return (
          <Disclosure
            key={st.step_id}
            defaultOpen={st.status === 'failed' && has}
            summary={
              <span className="flex w-full items-center justify-between gap-3">
                <span className="font-mono">{st.step_id}</span>
                <span className="flex items-center gap-2">
                  {counts && <span className="text-fg-muted">{counts}</span>}
                  {before && <span className="text-fg-muted">{before}</span>}
                  {st.duration_seconds > 0 && (
                    <span className="text-fg-muted">
                      {formatElapsed(st.duration_seconds * 1000)}
                    </span>
                  )}
                  <Badge variant={VARIANT[st.status] ?? 'default'}>
                    {stepStatusLabel(st.status)}
                  </Badge>
                </span>
              </span>
            }
          >
            <div className="flex flex-col gap-3 px-4 py-3 text-xs">
              {st.error && (
                <p className="whitespace-pre-wrap break-words text-danger">
                  {st.error}
                </p>
              )}
              {runId && st.status !== 'skipped' && (
                <StepGaveFor runId={runId} stepId={st.step_id} />
              )}
              {notes.length > 0 && (
                <div>
                  <h3 className="mb-1 font-medium text-fg-muted">
                    {GLOSSARY.hostNotes}
                  </h3>
                  <ul className="text-fg-muted">
                    {notes.map((n, i) => (
                      <li key={i}>{n}</li>
                    ))}
                  </ul>
                </div>
              )}
              {log.length > 0 ? (
                <pre
                  aria-label={`${st.step_id} output`}
                  className="max-h-[40vh] overflow-auto rounded border border-border bg-canvas-inset p-3 font-mono"
                >
                  {log.join('\n')}
                </pre>
              ) : runId ? null : (
                <p className="text-fg-muted">No output.</p>
              )}
              <StepEnvironment environment={env} />
            </div>
          </Disclosure>
        )
      })}
    </section>
  )
}
