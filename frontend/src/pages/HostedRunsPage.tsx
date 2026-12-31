import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router'
import { runsApi, type RunRow } from '../api/workflows'
import { Badge, Page, Problem, ProgressBar } from '../components/ui'
import { runStatusLabel } from '../utils/glossary'
import JobStatusBadge from '../components/jobs/JobStatusBadge'
import { LoadingState } from '../components/ui/States'
import { formatDuration } from '../utils/dbFormat'
import { formatDateTime } from '../utils/dates'
import {
  FAST_MS,
  SLOW_MS,
  elapsedMs,
  formatElapsed,
  fraction,
  isActive,
  useNow,
  STATUS_VARIANT,
} from './hostedRuns'
import { triggerText } from '../utils/startsText'
import { livePoll } from '../hooks/useLiveUpdates'

type Filter = 'all' | 'active' | 'approval' | 'completed' | 'failed'

const FILTERS: { id: Filter; label: string; match: (r: RunRow) => boolean }[] =
  [
    { id: 'all', label: 'All', match: () => true },
    { id: 'active', label: 'In progress', match: isActive },
    {
      id: 'approval',
      label: 'Waiting for approval',
      match: (r) => r.status === 'approval' || r.status === 'review',
    },
    {
      id: 'completed',
      label: 'Completed',
      match: (r) => r.status === 'completed',
    },
    { id: 'failed', label: 'Failed', match: (r) => r.status === 'failed' },
  ]

function Progress({ run, now }: { run: RunRow; now: number }) {
  const f = fraction(run)
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-fg-muted">
        {run.step ? `Step ${run.step}` : 'Waiting to start'}
        {run.steps_total
          ? ` (${run.steps_done ?? 0} of ${run.steps_total})`
          : ''}
        {run.status === 'running'
          ? ` · ${formatElapsed(elapsedMs(run, now))}`
          : ''}
      </span>
      {f != null && (
        <div className="flex items-center gap-2">
          <ProgressBar
            fraction={f}
            label={`${run.workflow} progress`}
            className="w-32"
            thin
          />
          <span className="text-xs text-fg-muted">
            {run.done?.toLocaleString()} of {run.total?.toLocaleString()}
          </span>
        </div>
      )}
    </div>
  )
}

/** The status, with "completed with N warnings" as its own badge. */
export function RunBadge({ run }: { run: RunRow }) {
  const refused = run.not_allowed_count ?? 0
  if (run.status === 'completed' && refused > 0)
    return (
      <Badge variant="attention">
        {run.counts?.changed != null
          ? `Saved ${run.counts.changed.toLocaleString()} · `
          : ''}
        {refused.toLocaleString()} not allowed
      </Badge>
    )
  if (run.status === 'completed' && (run.warning_count ?? 0) > 0)
    return <JobStatusBadge status="completed" warnings={run.warning_count} />
  return (
    <Badge variant={STATUS_VARIANT[run.status] ?? 'default'}>
      {runStatusLabel(run.status)}
    </Badge>
  )
}

function Row({ run, now }: { run: RunRow; now: number }) {
  return (
    <tr className="border-t border-border align-top">
      <td className="px-3 py-2 font-mono text-sm">
        <Link to={`/runs/${run.id}`} className="text-accent hover:underline">
          {run.workflow}
        </Link>
      </td>
      <td className="px-3 py-2">
        <RunBadge run={run} />
        {isActive(run) && <Progress run={run} now={now} />}
      </td>
      <td className="px-3 py-2 text-sm text-fg-muted">
        {triggerText(run.trigger)}
      </td>
      <td className="px-3 py-2 text-sm text-fg-muted">
        {run.batch_size.toLocaleString()}
      </td>
      <td className="px-3 py-2 text-sm text-fg-muted">
        {formatDateTime(run.started_at ?? run.created_at)}
      </td>
      <td className="px-3 py-2 text-sm text-fg-muted">
        {formatDuration(run.duration_seconds)}
      </td>
    </tr>
  )
}

/** The Runs page where the host makes the runs: its list, newest first, with
 * what is in progress shown live. */
export default function HostedRunsPage() {
  const [params] = useSearchParams()
  const workflow = params.get('workflow') ?? undefined
  const [filter, setFilter] = useState<Filter>('all')
  const { data, isLoading, error } = useQuery({
    queryKey: ['hosted-runs', workflow],
    queryFn: () => runsApi.list(workflow),
    refetchInterval: (q) =>
      livePoll(q.state.data?.some(isActive) ? FAST_MS : SLOW_MS),
  })
  const runs = data ?? []
  const anyActive = runs.some(isActive)
  const now = useNow(anyActive)
  const shown = runs.filter(FILTERS.find((f) => f.id === filter)!.match)
  return (
    <Page
      title="Runs"
      loading={isLoading ? <LoadingState /> : undefined}
      // (a failed refresh keeps the list, with the reason above it)
      error={!data && error ? error.message : undefined}
    >
      <Problem of={error} />
      {runs.length === 0 ? (
        <p className="text-sm text-fg-muted">No runs yet.</p>
      ) : (
        <>
          <div
            className="mb-3 flex flex-wrap gap-2"
            role="group"
            aria-label="Show runs"
          >
            {FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                aria-pressed={filter === f.id}
                onClick={() => setFilter(f.id)}
                className={`rounded-full border px-3 py-1 text-sm ${
                  filter === f.id
                    ? 'border-accent bg-accent-subtle text-fg'
                    : 'border-border text-fg-muted hover:text-fg'
                }`}
              >
                {f.label} ({runs.filter(f.match).length})
              </button>
            ))}
          </div>
          {shown.length === 0 ? (
            <p className="text-sm text-fg-muted">Nothing here.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead className="text-xs text-fg-muted">
                  <tr>
                    {[
                      'Workflow',
                      'Status',
                      'Started by',
                      'Records',
                      'Started',
                      'Took',
                    ].map((h) => (
                      <th key={h} className="px-3 py-2 font-medium">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {shown.map((r) => (
                    <Row key={r.id} run={r} now={now} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </Page>
  )
}
