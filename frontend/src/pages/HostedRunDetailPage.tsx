import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router'
import { runsApi, type RunRow } from '../api/workflows'
import { Badge, Button, Page, ProgressBar } from '../components/ui'
import RunArtifacts from '../components/jobs/RunArtifacts'
import RunWarnings from '../components/jobs/RunWarnings'
import { RunBadge } from './HostedRunsPage'
import { ErrorState, LoadingState } from '../components/ui/States'
import {
  countsText,
  elapsedMs,
  formatElapsed,
  fraction,
  isActive,
  useNow,
  viewRunUrl,
} from './hostedRuns'

const VARIANT: Record<string, 'success' | 'danger' | 'accent' | 'default'> = {
  completed: 'success',
  failed: 'danger',
  running: 'accent',
}

const POLL_MS = 2000

/** One run where the host makes the runs. While it is going the log follows
 * it (the page asks again every couple of seconds); once it has finished it
 * stops asking. What the host allows (stop, run again, again on the failed
 * records, fresh) is offered here, so the run has this one page. */
export default function HostedRunDetailPage() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [fresh, setFresh] = useState(false)
  const {
    data: run,
    error,
    isLoading,
  } = useQuery({
    queryKey: ['hosted-run', id],
    queryFn: () => runsApi.get(id),
    refetchInterval: (q) =>
      q.state.data && !isActive(q.state.data) ? false : POLL_MS,
  })
  const stop = useMutation({
    mutationFn: () => runsApi.cancel(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['hosted-run', id] }),
  })
  const again = useMutation({
    mutationFn: (only_failed: boolean) =>
      runsApi.rerun(id, { only_failed, fresh }),
    onSuccess: (next: RunRow) => {
      qc.invalidateQueries({ queryKey: ['hosted-runs'] })
      nav(`/runs/${next.id}`)
    },
  })
  const live = !!run && isActive(run)
  const now = useNow(live)
  const crumbs = [{ label: 'Runs', to: '/runs' }]
  if (isLoading) return <Page breadcrumbs={crumbs} loading={<LoadingState />} />
  if (error || !run)
    return (
      <Page
        breadcrumbs={crumbs}
        error={<ErrorState message={error ? error.message : 'Run not found'} />}
      />
    )
  const f = fraction(run)
  const view = viewRunUrl(run)
  const options = run.rerun_options ?? []
  const failed = run.failed_records ?? []
  const warnings = run.warnings ?? []
  const counts = countsText(run.counts)
  const actionError = (stop.error ?? again.error) as Error | null
  return (
    <Page
      breadcrumbs={crumbs}
      title={run.workflow}
      meta={
        <span className="flex items-center gap-2">
          <RunBadge run={run} />
          {live && run.step && <span>Step {run.step}</span>}
          {live && <span>{formatElapsed(elapsedMs(run, now))}</span>}
          {view && (
            <a
              href={view}
              target="_blank"
              rel="noopener noreferrer"
              className="text-accent hover:underline"
            >
              View run
            </a>
          )}
        </span>
      }
    >
      {live && f != null && (
        <div className="mb-3 flex items-center gap-2">
          <ProgressBar fraction={f} label="Progress" />
          <span className="text-sm text-fg-muted">
            {run.done?.toLocaleString()} of {run.total?.toLocaleString()}
          </span>
        </div>
      )}
      {counts && <p className="mb-3 text-sm">{counts}</p>}
      {run.error && <p className="mb-3 text-sm text-danger">{run.error}</p>}
      {(run.can_cancel && live) || (run.can_rerun && !live) ? (
        <div className="mb-3 flex flex-wrap items-center gap-3">
          {live ? (
            <Button disabled={stop.isPending} onClick={() => stop.mutate()}>
              Stop
            </Button>
          ) : (
            <>
              <Button
                disabled={again.isPending}
                onClick={() => again.mutate(false)}
              >
                Run again
              </Button>
              {options.includes('only_failed') && failed.length > 0 && (
                <Button
                  disabled={again.isPending}
                  onClick={() => again.mutate(true)}
                >
                  Run again on failed
                </Button>
              )}
              {options.includes('fresh') && (
                <label className="flex items-center gap-1.5 text-sm">
                  <input
                    type="checkbox"
                    checked={fresh}
                    onChange={(e) => setFresh(e.target.checked)}
                  />
                  Run fresh
                </label>
              )}
            </>
          )}
        </div>
      ) : null}
      {actionError && (
        <p role="alert" className="mb-3 text-sm text-danger">
          {actionError.message}
        </p>
      )}
      {(run.steps ?? []).length > 0 && (
        <section aria-label="Steps" className="mb-3">
          <ul className="divide-y divide-border-muted rounded-md border border-border text-sm">
            {(run.steps ?? []).map((st) => (
              <li
                key={st.step_id}
                className="flex items-center justify-between gap-3 px-4 py-2"
              >
                <span className="font-mono">{st.step_id}</span>
                <span className="flex items-center gap-2">
                  {st.duration_seconds > 0 && (
                    <span className="text-fg-muted">
                      {formatElapsed(st.duration_seconds * 1000)}
                    </span>
                  )}
                  <Badge variant={VARIANT[st.status] ?? 'default'}>
                    {st.status}
                  </Badge>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {warnings.length > 0 && (
        <div className="mb-3">
          <h3 className="mb-2 text-sm font-medium text-fg">
            Warnings ({run.warning_count || warnings.length})
          </h3>
          <RunWarnings notes={warnings} />
        </div>
      )}
      {failed.length > 0 && (
        <section aria-label="Failed records" className="mb-3">
          <h3 className="mb-2 text-sm font-medium text-fg">
            Failed records ({failed.length}
            {failed.length >= 100 ? '+' : ''})
          </h3>
          <ul className="divide-y divide-border-muted rounded-md border border-border text-sm">
            {failed.map((r) => (
              <li key={r.record_id} className="flex gap-3 px-4 py-2">
                <Link
                  to={`/records/${r.record_id}`}
                  className="shrink-0 font-mono text-accent hover:underline"
                >
                  {r.record_id.slice(0, 8)}
                </Link>
                <span className="min-w-0 break-words text-fg-muted">
                  {r.error}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <RunArtifacts runId={run.id} artifacts={run.artifacts ?? []} />
      <pre
        aria-label="Log"
        className="max-h-[60vh] overflow-auto rounded border border-border bg-canvas-inset p-3 font-mono text-xs"
      >
        {run.log || (live ? 'Waiting for output…' : 'No output.')}
      </pre>
    </Page>
  )
}
