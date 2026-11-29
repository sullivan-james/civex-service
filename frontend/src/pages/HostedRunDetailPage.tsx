import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router'
import { runsApi } from '../api/workflows'
import { Badge, Page, ProgressBar } from '../components/ui'
import RunArtifacts from '../components/jobs/RunArtifacts'
import { ErrorState, LoadingState } from '../components/ui/States'
import {
  elapsedMs,
  formatElapsed,
  fraction,
  isActive,
  useNow,
} from './hostedRuns'

const VARIANT: Record<string, 'success' | 'danger' | 'accent' | 'default'> = {
  completed: 'success',
  failed: 'danger',
  running: 'accent',
}

const POLL_MS = 2000

/** One run where the host makes the runs. While it is going the log follows
 * it (the page asks again every couple of seconds); once it has finished it
 * stops asking. */
export default function HostedRunDetailPage() {
  const { id = '' } = useParams()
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
  return (
    <Page
      breadcrumbs={crumbs}
      title={run.workflow}
      meta={
        <span className="flex items-center gap-2">
          <Badge variant={VARIANT[run.status] ?? 'default'}>{run.status}</Badge>
          {live && run.step && <span>Step {run.step}</span>}
          {live && <span>{formatElapsed(elapsedMs(run, now))}</span>}
          {run.url && (
            <a
              href={run.url}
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
      {run.error && <p className="mb-3 text-sm text-danger">{run.error}</p>}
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
