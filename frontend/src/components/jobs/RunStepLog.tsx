import { Badge, Disclosure } from '../ui'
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
}

const VARIANT: Record<string, 'success' | 'danger' | 'accent' | 'default'> = {
  completed: 'success',
  success: 'success',
  failed: 'danger',
  running: 'accent',
}

/** Each step of a run with its own output, and the host's lines for it, so
 * what an install printed is on the run's page. A step that failed opens by
 * itself. */
export default function RunStepLog({ steps }: { steps: StepLogEntry[] }) {
  if (steps.length === 0) return null
  return (
    <section aria-label="Steps" className="mb-3 flex flex-col gap-2">
      {steps.map((st) => {
        const log = st.log ?? []
        const notes = st.notes ?? []
        const has = log.length > 0 || notes.length > 0
        const env = st.environment ?? {}
        return (
          <Disclosure
            key={st.step_id}
            defaultOpen={st.status === 'failed' && has}
            summary={
              <span className="flex w-full items-center justify-between gap-3">
                <span className="font-mono">{st.step_id}</span>
                <span className="flex items-center gap-2">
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
              ) : (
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
