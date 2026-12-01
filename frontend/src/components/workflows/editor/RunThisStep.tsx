import { lazy, Suspense, useState } from 'react'
import { Button } from '../../ui'
import { runKey, useSample } from '../Sample'
import { GavePreview } from '../builder/StepGave'
import { gaveOf as gaveList, gaveLine } from '../../../utils/stepGave'
import { Disclosure } from '../../ui'
import { useSources } from './SourceChooser'
import { useHasFeature } from '../../../hooks/useFeatures'
import { Outcome } from '../TrialPanel'
import { useWorkflowFiles } from '../WorkflowFiles'
import { failedPlace } from '../../../utils/editorLanguages'
import type { StepInfo } from '../../../api/steps'
import type { TrialMany, TrialResult } from '../../../api/workflows'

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

/** "Run this step": a Try narrowed to this step, asked only by the button
 * (it costs quota). Shows what the Try shows, and what the step gave. */
export function RunThisStep({
  step,
  content,
  scripts,
  plugins,
  declared,
  onDeclare,
  schema,
  index,
  onFailedLine,
}: {
  step: string
  /** The step's place (from 0): earlier steps are what it may have to run. */
  index: number
  /** The kind of record it runs on, for choosing a record. */
  schema: string
  /** The line of the commands that failed, or null. */
  onFailedLine: (line: number | null) => void
  content: string
  scripts: Record<string, string>
  plugins: StepInfo[]
  declared: string[]
  /** Add names the step gave to its `outputs:`. */
  onDeclare: (names: string[]) => void
}) {
  const { files, setFailure } = useWorkflowFiles()
  const { id: sample, run, running, since, problem, toFix, steps } = useSample()
  const ran = steps[step]
  const stale = !!ran && ran.key !== runKey(content, scripts)
  const printed = ((ran?.exec.outputs?.log as string[] | undefined) ?? []).join(
    '\n',
  )
  const [answer, setAnswer] = useState<TrialMany | null>(null)
  const { data: groups } = useSources(content, scripts, index)
  // What has to run first for this step to have its inputs for this sample.
  const first = (groups ?? [])
    .filter(
      (g) => g.origin === 'step' && (g.step ?? 0) <= index && g.state !== 'ran',
    )
    .map((g) => g.step as number)
  const label =
    first.length === 0
      ? 'Run this step'
      : first.length === 1
        ? `Run step ${first[0]}, then this one`
        : `Run steps ${first[0]}–${first[first.length - 1]}, then this one`
  const [terminal, setTerminal] = useState(false)
  const hasFeature = useHasFeature()
  const one = answer?.trials[0]
  const result = one?.result ?? null
  return (
    <div className="space-y-2">
      <Button
        size="sm"
        variant="primary"
        disabled={running !== null || !sample}
        onClick={() =>
          void run(content, scripts, step).then((data) => {
            setAnswer(data)
            if (!data) return
            const result = data.trials[0]?.result
            // What the run left in $CIVEX_OUT is kept as results, by name.
            const left = result?.steps.find((s) => s.step_id === step)?.outputs
              ?.undeclared
            const found = (
              Array.isArray(left)
                ? (left as { name: string; adoptable: boolean }[])
                : []
            )
              .filter((u) => u.adoptable)
              .map((u) => u.name)
              .filter((k) => !declared.includes(k))
            if (found.length) onDeclare(found)
            onFailedLine(failedLine(result))
            // A file the error names (a traceback, a compiler's
            // `main.c:12`) is opened with its line marked.
            const logs = (result?.steps ?? [])
              .flatMap((s) => (s.outputs?.log as string[] | undefined) ?? [])
              .join('\n')
            setFailure(
              result?.error
                ? failedPlace(`${result.error.message}\n${logs}`, files)
                : null,
            )
          })
        }
      >
        {running !== null ? 'Running…' : label}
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
      {terminal && (
        <Suspense fallback={null}>
          <XTerm
            path="/terminal/step"
            height="280px"
            hello={{
              content,
              step,
              scripts,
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
          Running…
        </p>
      )}
      {result && <Outcome result={result} plugins={plugins} />}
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
