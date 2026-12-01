import type { ReactNode } from 'react'
import { runKey, useSample } from '../Sample'
import { Outcome } from '../TrialPanel'
import { wouldDo } from '../../../utils/stepGave'
import type { StepInfo } from '../../../api/steps'

/** The Test side of the Steps tab: plainly apart from Build, so nobody takes
 * choosing a record to test on for changing it. */
export function TestPane({ children }: { children: ReactNode }) {
  return (
    <section
      aria-label="Test"
      className="flex min-w-0 flex-col gap-3 rounded-lg border-2 border-dashed border-attention-muted bg-canvas-subtle p-3 xl:sticky xl:top-2 xl:max-h-[calc(100vh-1rem)] xl:overflow-y-auto"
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
}: {
  content: string
  scripts: Record<string, string>
  plugins: StepInfo[]
  /** A kind's name as people read it. */
  label?: (schema: string) => string
}) {
  const { last } = useSample()
  if (!last || last.step !== null) return null
  const stale = last.key !== runKey(content, scripts)
  return (
    <div className={`space-y-2 ${stale ? 'opacity-60' : ''}`}>
      {stale && (
        <p className="text-xs text-fg-muted">
          Out of date: from before the last change.
        </p>
      )}
      <Outcome
        result={last.result}
        plugins={plugins}
        summary={`${wouldDo(last.result.changes, label)}.`}
      />
    </div>
  )
}
