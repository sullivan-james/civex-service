import { CHART_PALETTE } from '../analytics/chartTheme'
import { formatElapsed } from '../../pages/hostedRuns'
import { stepName } from '../../utils/workflowFlow'
import { runnerTime } from '../../utils/stepBuilt'
import type { RunPhases, RunStats as Stats } from '../../pages/runSummary'

const PHASES: [keyof RunPhases, string][] = [
  ['waiting', 'Waiting for a runner'],
  ['preparing', 'Setting up'],
  ['running', 'Running'],
  ['saving', 'Saving'],
]

const secs = (s: number) => (s > 0 && s < 1 ? '<1s' : formatElapsed(s * 1000))

function Cell({
  label,
  children,
}: {
  label: string
  children: React.ReactNode
}) {
  return (
    <div className="flex w-32 shrink-0 flex-col gap-1">
      <dt className="text-xs font-medium uppercase tracking-wide text-fg-muted">
        {label}
      </dt>
      <dd className="flex flex-col gap-1 text-sm tabular-nums text-fg">
        {children}
      </dd>
    </div>
  )
}

/** A thin bar: `value` of `max`. */
function Meter({
  value,
  max,
  label,
}: {
  value: number
  max: number
  label: string
}) {
  const f = Math.max(0, Math.min(1, value / max))
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuenow={value}
      aria-valuemin={0}
      aria-valuemax={max}
      title={label}
      className="h-1.5 w-full overflow-hidden rounded-full bg-border-muted"
    >
      <div
        className={`h-full rounded-full ${f > 0.9 ? 'bg-attention' : 'bg-accent'}`}
        style={{ width: `${f * 100}%` }}
      />
    </div>
  )
}

/** Where the steps' time went, one stacked bar with its key. */
function Phases({ phases }: { phases: RunPhases }) {
  const shown = PHASES.filter(([k]) => phases[k] > 0)
  const total = shown.reduce((a, [k]) => a + phases[k], 0)
  return (
    <>
      <div className="flex h-1.5 w-full gap-0.5" aria-hidden>
        {shown.map(([k, label]) => (
          <div
            key={k}
            title={`${label}: ${secs(phases[k])}`}
            className="h-full rounded-sm first:rounded-l-full last:rounded-r-full"
            style={{
              width: `${(phases[k] / total) * 100}%`,
              minWidth: 3,
              background: CHART_PALETTE[PHASES.findIndex(([p]) => p === k)],
            }}
          />
        ))}
      </div>
      <ul className="flex flex-wrap gap-x-3 text-xs text-fg-muted">
        {shown.map(([k, label]) => (
          <li key={k} className="flex items-center gap-1">
            <span
              className="inline-block size-2 rounded-full"
              style={{
                background: CHART_PALETTE[PHASES.findIndex(([p]) => p === k)],
              }}
            />
            {label} <span className="text-fg">{secs(phases[k])}</span>
          </li>
        ))}
      </ul>
    </>
  )
}

/** The run's figures in one row under its tiles: runner minutes, where the
 * steps' time went, records a minute, the slowest step, and the most memory
 * and CPU a step used of what it was given. Only what is known. */
export default function RunStats({
  stats,
  runnerClass,
}: {
  stats: Stats
  runnerClass?: string | null
}) {
  const { minutes, phases, perMinute, slowest, memory, cpu } = stats
  if (!minutes && !phases && !perMinute && !slowest && !memory && !cpu)
    return null
  return (
    <dl
      aria-label="Figures"
      className="flex flex-wrap gap-x-6 gap-y-3 rounded-md border border-border px-3 py-2"
    >
      {minutes != null && minutes > 0 && (
        <Cell label="Runner time">
          <span>
            {runnerTime(minutes)}
            {runnerClass && (
              <span className="text-fg-muted"> · {runnerClass}</span>
            )}
          </span>
        </Cell>
      )}
      {phases && (
        <div className="flex min-w-56 flex-1 flex-col gap-1">
          <dt className="text-xs font-medium uppercase tracking-wide text-fg-muted">
            Time in steps
          </dt>
          <dd className="flex flex-col gap-1 tabular-nums">
            <Phases phases={phases} />
          </dd>
        </div>
      )}
      {perMinute != null && (
        <Cell label="Records a minute">
          {perMinute < 10
            ? perMinute.toFixed(1)
            : Math.round(perMinute).toLocaleString()}
        </Cell>
      )}
      {slowest && (
        <Cell label="Slowest step">
          <span>
            {stepName(slowest.step)}{' '}
            <span className="text-fg-muted">{secs(slowest.seconds)}</span>
          </span>
        </Cell>
      )}
      {memory && (
        <Cell label="Peak memory">
          <span>
            {Math.round(memory.peak).toLocaleString()} MB
            {memory.given && (
              <span className="text-fg-muted">
                {' '}
                of {memory.given.toLocaleString()}
              </span>
            )}
          </span>
          {memory.given ? (
            <Meter
              value={memory.peak}
              max={memory.given}
              label="Peak memory of what it was given"
            />
          ) : null}
        </Cell>
      )}
      {cpu && (
        <Cell label="CPU">
          <span>
            {cpu.used.toFixed(2)}
            {cpu.given && (
              <span className="text-fg-muted"> of {cpu.given}</span>
            )}
          </span>
          {cpu.given ? (
            <Meter
              value={cpu.used}
              max={cpu.given}
              label="CPU used of what it was given"
            />
          ) : null}
        </Cell>
      )}
    </dl>
  )
}
