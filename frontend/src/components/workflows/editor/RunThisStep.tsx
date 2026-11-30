import { Button } from '../../ui'
import { useFeatures } from '../../../hooks/useFeatures'
import { useStepTrial } from '../../../hooks/useWorkflows'
import { triesOnHost } from '../../../utils/features'
import { Outcome } from '../TrialPanel'
import type { StepInfo } from '../../../api/steps'
import type { TrialResult } from '../../../api/workflows'

/** What a step gave that a later step can use, as `name: value`. */
const BUILT_IN = new Set([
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
}: {
  step: string
  content: string
  scripts: Record<string, string>
  plugins: StepInfo[]
  declared: string[]
  /** Add names the step gave to its `outputs:`. */
  onDeclare: (names: string[]) => void
}) {
  const onHost = triesOnHost(useFeatures())
  const trial = useStepTrial(onHost)
  const one = trial.data?.trials[0]
  const result = one?.result ?? null
  const gave = result ? gaveOf(result, step) : []
  const undeclared = gave.map(([k]) => k).filter((k) => !declared.includes(k))
  return (
    <div className="space-y-2">
      <Button
        size="sm"
        disabled={trial.isPending}
        onClick={() => trial.mutate({ content, scripts, step })}
      >
        {trial.isPending ? 'Running…' : 'Run this step'}
      </Button>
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
          {undeclared.length > 0 && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => onDeclare(undeclared)}
            >
              Give {undeclared.join(', ')} to later steps
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
