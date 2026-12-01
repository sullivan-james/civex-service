import { lazy, Suspense, useState } from 'react'
import { Button } from '../../ui'
import { runKey, typedValues, useSample } from '../Sample'
import { GavePreview } from '../builder/StepGave'
import { gaveOf as gaveList, gaveLine } from '../../../utils/stepGave'
import { Disclosure } from '../../ui'
import { useSources } from './SourceChooser'
import { useHasFeature } from '../../../hooks/useFeatures'
import { Outcome } from '../TrialPanel'
import type { StepInfo } from '../../../api/steps'
import type { TrialResult } from '../../../api/workflows'

/** The terminal (and xterm with it) is loaded when one is opened. */
const XTerm = lazy(() =>
  import('../../terminal/XTerm').then((m) => ({ default: m.XTerm })),
)

/** The line of the commands a failed run names (`at line 3 of the commands`). */
export function failedLine(
  result: TrialResult | null | undefined,
): number | null {
  const m = /at line (\d+) of the commands/.exec(result?.error?.message ?? '')
  return m ? Number(m[1]) : null
}

/** "Test this step", in the Test pane: a test narrowed to the open step,
 * asked only by the button (it costs quota). Shows what the test shows: what
 * the step gave, what it printed, and a terminal in its sandbox. */
export function RunThisStep({
  step,
  content,
  scripts,
  plugins,
  index,
  onTest,
}: {
  step: string
  /** The step's place (from 0): earlier steps are what it may have to run. */
  index: number
  content: string
  scripts: Record<string, string>
  plugins: StepInfo[]
  /** Tests up to this step (the builder handles what the test gave). */
  onTest: (step: string) => void
}) {
  const {
    id: sample,
    canTest,
    running,
    since,
    problem,
    toFix,
    steps,
    last,
    values,
    given,
  } = useSample()
  const ran = steps[step]
  const key = runKey(content, scripts)
  const stale = !!ran && ran.key !== key
  const printed = ((ran?.exec.outputs?.log as string[] | undefined) ?? []).join(
    '\n',
  )
  const { data: groups } = useSources(content, scripts, index)
  // What has to run first for this step to have its inputs for this sample.
  const first = (groups ?? [])
    .filter(
      (g) => g.origin === 'step' && (g.step ?? 0) <= index && g.state !== 'ran',
    )
    .map((g) => g.step as number)
  const label =
    first.length === 0
      ? 'Test this step'
      : first.length === 1
        ? `Test step ${first[0]}, then this one`
        : `Test steps ${first[0]}–${first[first.length - 1]}, then this one`
  const [terminal, setTerminal] = useState(false)
  const hasFeature = useHasFeature()
  const result = last && last.step === step ? last.result : null
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="primary"
          disabled={running !== null || !canTest}
          onClick={() => onTest(step)}
        >
          {running !== null ? 'Testing…' : label}
        </Button>
        {((hasFeature('terminal') && hasFeature('local_workflows')) ||
          hasFeature('hosted_terminal')) && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setTerminal((t) => !t)}
          >
            {terminal ? 'Close the terminal' : 'Open a terminal'}
          </Button>
        )}
      </div>
      {terminal && (
        <Suspense fallback={null}>
          <XTerm
            path="/terminal/step"
            height="280px"
            hello={{
              content,
              step,
              scripts,
              values: typedValues(values, given),
              ...(sample ? { record_id: sample } : {}),
            }}
          />
        </Suspense>
      )}
      {(toFix[step] ?? problem) && (
        <p className="whitespace-pre-wrap text-sm text-danger">
          {toFix[step] ?? problem}
        </p>
      )}
      {running === step && since && (
        <p className="text-sm text-fg-muted" role="status">
          Testing…
        </p>
      )}
      {result && (
        <div className={last && last.key !== key ? 'opacity-60' : ''}>
          <Outcome result={result} plugins={plugins} />
        </div>
      )}
      {ran && ran.exec.status === 'success' && (
        <div className={`space-y-2 ${stale ? 'opacity-60' : ''}`}>
          {stale && (
            <p className="text-xs text-fg-muted">
              Out of date: from before the last change.
            </p>
          )}
          {gaveList(ran.exec).map((g) => (
            <div key={g.name} className="space-y-1">
              <p className="text-xs font-medium">{gaveLine(g)}</p>
              {g.kind !== 'value' && <GavePreview gave={g} />}
            </div>
          ))}
        </div>
      )}
      {printed && (
        <Disclosure summary="What it printed">
          <pre className="max-h-64 overflow-auto p-3 font-mono text-xs">
            {printed}
          </pre>
        </Disclosure>
      )}
    </div>
  )
}
