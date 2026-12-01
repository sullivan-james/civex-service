import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router'
import { runsApi, type RunRow } from '../api/workflows'
import { Button, Disclosure, Page, ProgressBar } from '../components/ui'
import RunStepLog from '../components/jobs/RunStepLog'
import { GLOSSARY } from '../utils/glossary'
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
} from './hostedRuns'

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
  const options = run.rerun_options ?? []
  const failed = run.failed_records ?? []
  const warnings = run.warnings ?? []
  const counts = countsText(run.counts)
  const hasStepLogs = (run.steps ?? []).some(
    (st) => (st.log?.length ?? 0) > 0 || (st.notes?.length ?? 0) > 0,
  )
  const actionError = (stop.error ?? again.error) as Error | null
  return (
    <Page
      breadcrumbs={crumbs}
      title={run.workflow}
      meta={
        <span className="flex items-center gap-2">
          <RunBadge run={run} />
          {live && run.step && (
            <span>
              {GLOSSARY.step} {run.step}
            </span>
          )}
          {live && <span>{formatElapsed(elapsedMs(run, now))}</span>}
        </span>
      }
    >
      {f != null && (
        <div className="mb-3 flex items-center gap-2">
          <ProgressBar fraction={f} label="Progress" />
          <span className="text-sm text-fg-muted">
            {run.done?.toLocaleString()} of {run.total?.toLocaleString()}{' '}
            records
          </span>
        </div>
      )}
      {counts && <p className="mb-3 text-sm">{counts}</p>}
      {run.error && <p className="mb-3 text-sm text-danger">{run.error}</p>}
      {(run.can_cancel && live) || (run.can_rerun && !live) ? (
        <div className="mb-3 flex flex-wrap items-center gap-3">
          {live ? (
            <Button disabled={stop.isPending} onClick={() => stop.mutate()}>
              {GLOSSARY.stop}
            </Button>
          ) : (
            <>
              <Button
                disabled={again.isPending}
                onClick={() => again.mutate(false)}
              >
                {GLOSSARY.runAgain}
              </Button>
              {options.includes('only_failed') && failed.length > 0 && (
                <Button
                  disabled={again.isPending}
                  onClick={() => again.mutate(true)}
                >
                  {GLOSSARY.runAgainOnFailed}
                </Button>
              )}
              {options.includes('fresh') && (
                <label className="flex items-center gap-1.5 text-sm">
                  <input
                    type="checkbox"
                    checked={fresh}
                    onChange={(e) => setFresh(e.target.checked)}
                  />
                  {GLOSSARY.runFresh}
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
      <RunStepLog steps={run.steps ?? []} />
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
      {hasStepLogs && !run.log && !live ? null : hasStepLogs ? (
        <Disclosure summary="Other lines">
          <div className="p-3">
            <pre
              aria-label="Log"
              className="max-h-[60vh] overflow-auto rounded border border-border bg-canvas-inset p-3 font-mono text-xs"
            >
              {run.log || (live ? 'Waiting for output…' : 'No output.')}
            </pre>
          </div>
        </Disclosure>
      ) : (
        <pre
          aria-label="Log"
          className="max-h-[60vh] overflow-auto rounded border border-border bg-canvas-inset p-3 font-mono text-xs"
        >
          {run.log || (live ? 'Waiting for output…' : 'No output.')}
        </pre>
      )}
    </Page>
  )
}
