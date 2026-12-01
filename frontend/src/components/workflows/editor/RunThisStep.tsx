import { lazy, Suspense, useState } from 'react'
import { Button } from '../../ui'
import { useQueryClient } from '@tanstack/react-query'
import { useSample } from '../Sample'
import { useSources } from './SourceChooser'
import { useHasFeature } from '../../../hooks/useFeatures'
import { useFeatures } from '../../../hooks/useFeatures'
import { useStepTrial } from '../../../hooks/useWorkflows'
import { triesOnHost } from '../../../utils/features'
import { Outcome } from '../TrialPanel'
import { useWorkflowFiles } from '../WorkflowFiles'
import { failedPlace } from '../../../utils/editorLanguages'
import type { StepInfo } from '../../../api/steps'
import type { TrialResult } from '../../../api/workflows'

/** The terminal (and xterm with it) is loaded when one is opened. */
const XTerm = lazy(() =>
  import('../../terminal/XTerm').then((m) => ({ default: m.XTerm })),
)

/** What a step gave that a later step can use, as `name: value`. */
const BUILT_IN = new Set([
  'undeclared',
  'notes',
  'log',
  'warnings',
  'resolved',
  'environment',
  'exit_code',
  'items',
  'items_failed',
  'ok',
  'error',
])
export function gaveOf(result: TrialResult, step: string) {
  const outputs = result.steps.find((s) => s.step_id === step)?.outputs ?? {}
  return Object.entries(outputs).filter(
    ([k]) => !BUILT_IN.has(k) && !k.startsWith('records_') && k !== 'files',
  )
}

/** The line of the commands a failed run names (`at line 3 of the commands`). */
export function failedLine(
  result: TrialResult | null | undefined,
): number | null {
  const m = /at line (\d+) of the commands/.exec(result?.error?.message ?? '')
  return m ? Number(m[1]) : null
}

const short = (v: unknown) => {
  const t = typeof v === 'string' ? v : JSON.stringify(v)
  return t.length > 80 ? `${t.slice(0, 80)}…` : t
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
  const onHost = triesOnHost(useFeatures())
  const trial = useStepTrial(onHost)
  const { files, setFailure } = useWorkflowFiles()
  const { id: sample } = useSample()
  const qc = useQueryClient()
  const { data: groups } = useSources(content, scripts, index)
  // What has to run first for this step to have its inputs for this sample.
  const first = (groups ?? [])
    .filter(
      (g) =>
        g.origin === 'step' &&
        (g.step ?? 0) <= index &&
        g.state !== 'ran' &&
        !g.entries.some((e) => e.stand_in),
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
  const one = trial.data?.trials[0]
  const result = one?.result ?? null
  const gave = result ? gaveOf(result, step) : []
  return (
    <div className="space-y-2">
      <Button
        size="sm"
        disabled={trial.isPending}
        onClick={() =>
          trial.mutate(
            { content, scripts, step, recordIds: sample ? [sample] : [] },
            {
              onSuccess: (data) => {
                void qc.invalidateQueries({ queryKey: ['workflow-sources'] })
                void qc.invalidateQueries({
                  queryKey: ['workflow-input-columns'],
                })
                const result = data.trials[0]?.result
                // What the run left in $CIVEX_OUT is kept as results, by name.
                const left = result?.steps.find((s) => s.step_id === step)
                  ?.outputs?.undeclared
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
                  .flatMap(
                    (s) => (s.outputs?.log as string[] | undefined) ?? [],
                  )
                  .join('\n')
                setFailure(
                  result?.error
                    ? failedPlace(`${result.error.message}\n${logs}`, files)
                    : null,
                )
              },
            },
          )
        }
      >
        {trial.isPending ? 'Running…' : label}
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
      {trial.error && (
        <p className="text-sm text-danger">{trial.error.message}</p>
      )}
      {one?.problem && <p className="text-sm text-fg-muted">{one.problem}</p>}
      {result && (
        <div className="space-y-2">
          <Outcome result={result} plugins={plugins} />
          {gave.length > 0 && (
            <ul className="space-y-0.5 text-xs">
              {gave.map(([k, v]) => (
                <li key={k}>
                  <span className="font-mono">{k}</span>: {short(v)}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
