import type { ReactNode } from 'react'
import { runKey, useSample } from '../Sample'
import { Outcome } from '../Outcome'
import { notAllowedTail, wouldDo } from '../../../utils/stepGave'
import { saveOf } from '../../../api/saveStage'
import type { StepInfo } from '../../../api/steps'
import { Button } from '../../ui'

/** The Test side of the Steps tab: plainly apart from Build, so nobody takes
 * choosing a record to test on for changing it. */
export function TestPane({ children }: { children: ReactNode }) {
  return (
    <section
      aria-label="Test"
      className="flex min-w-0 flex-col gap-3 rounded-lg border-2 border-dashed border-attention-muted bg-canvas-subtle p-3"
    >
      <header>
        <h2 className="text-sm font-semibold">Test run · nothing is saved</h2>
        <p className="text-xs text-fg-muted">
          Tries the workflow on a record and shows what it would do. Your
          project is not changed.
        </p>
      </header>
      {children}
    </section>
  )
}

/** What the last test of every step would do, always as "would". */
export function TestOutcome({
  content,
  scripts,
  plugins,
  label,
  onAllow,
}: {
  /** Allows what the test changed that Permissions doesn't (the button
   * shows only when something wasn't allowed). */
  onAllow?: () => void
  content: string
  scripts: Record<string, string>
  plugins: StepInfo[]
  /** A kind's name as people read it. */
  label?: (schema: string) => string
}) {
  const { last } = useSample()
  if (!last || last.step !== null) return null
  const stale = last.key !== runKey(content, scripts)
  const refused = saveOf(last.result)?.not_allowed ?? 0
  return (
    <div className={`space-y-2 ${stale ? 'opacity-60' : ''}`}>
      {stale && (
        <p className="text-xs text-fg-muted">
          Out of date: from before the last change.
        </p>
      )}
      {onAllow && refused > 0 && !stale && (
        <Button size="sm" onClick={onAllow}>
          Allow these
        </Button>
      )}
      <Outcome
        result={last.result}
        plugins={plugins}
        summary={`${wouldDo(last.result.changes, label)}${notAllowedTail(saveOf(last.result))}.`}
      />
    </div>
  )
}

/** While a test runs: the last lines the open step printed so far (else the
 * step running now's), as it prints them. */
export function LiveLog({ step, index }: { step?: string; index?: number }) {
  const { live, running } = useSample()
  if (running === null) return null
  const steps = Object.values(live)
  const shown =
    (step && live[step]?.log.length ? live[step] : undefined) ??
    steps.find((s) => s.state === 'running' || s.state === 'preparing')
  if (!shown || shown.log.length === 0) return null
  const n = steps.findIndex((s) => s.id === shown.id)
  const label =
    shown.id === step && index !== undefined
      ? `Step ${index + 1}`
      : n >= 0
        ? `Step ${n + 1}`
        : shown.id
  return (
    <section aria-label={`What ${label} printed so far`} className="space-y-1">
      <h3 className="text-xs font-semibold text-fg-muted">{label} so far</h3>
      <pre
        role="log"
        aria-live="polite"
        className="max-h-60 overflow-auto rounded bg-canvas-inset p-2 font-mono text-xs whitespace-pre-wrap"
      >
        {shown.log.join('\n')}
      </pre>
    </section>
  )
}
