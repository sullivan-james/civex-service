import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { jobsApi, runsApi, type RunRow } from '../api/workflows'
import { Button, Disclosure, Page, ProgressBar } from '../components/ui'
import { ErrorState, LoadingState } from '../components/ui/States'
import RunSteps from '../components/jobs/RunSteps'
import RunImpact from '../components/jobs/RunImpact'
import RunArtifacts from '../components/jobs/RunArtifacts'
import RunWarnings from '../components/jobs/RunWarnings'
import { RecordLink } from '../components/records/RecordLink'
import { useCancelJob, useRerunJob, useWorkflows } from '../hooks/useWorkflows'
import { useRecord } from '../hooks/useRecords'
import { useCollection } from '../hooks/useCollections'
import { recordTrail } from '../utils/recordTrail'
import { GLOSSARY } from '../utils/glossary'
import { triggerText } from '../utils/startsText'
import { RunBadge } from './HostedRunsPage'
import {
  countsText,
  elapsedMs,
  formatElapsed,
  fraction,
  isActive,
  useNow,
} from './hostedRuns'

const POLL_MS = 2000

/** "2.5 runner minutes (small)": what a host's run cost, when it says. */
function costText(run: RunRow): string {
  if (!run.minutes) return ''
  const m = run.minutes < 10 ? run.minutes.toFixed(1) : Math.round(run.minutes)
  return `${m} runner minutes${run.runner_class ? ` (${run.runner_class})` : ''}`
}

/** One run, made here or by the host, on one page: where it stands, each
 * step and what it gave, what it changed (and undo), what it left to
 * download, its problems, and its log, folded. While it is going the page
 * asks again every couple of seconds. `hosted`: the host makes the runs, so
 * stopping and running again are the host's to allow. */
export default function RunPage({ hosted }: { hosted: boolean }) {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [fresh, setFresh] = useState(false)
  const {
    data: run,
    error,
    isLoading,
  } = useQuery({
    queryKey: ['run', id],
    queryFn: () => runsApi.get(id),
    refetchInterval: (q) =>
      q.state.data && !isActive(q.state.data) ? false : POLL_MS,
  })
  const live = !!run && isActive(run)
  const now = useNow(live)
  const { data: workflows } = useWorkflows()
  const { data: localArtifacts } = useQuery({
    queryKey: ['job-artifacts', id],
    queryFn: () => jobsApi.artifacts(id),
    enabled: !hosted && !!run && !live,
  })
  const cancelJob = useCancelJob()
  const rerunJob = useRerunJob()
  const refresh = () => qc.invalidateQueries({ queryKey: ['run', id] })
  const stop = useMutation({
    mutationFn: async (): Promise<unknown> =>
      hosted ? runsApi.cancel(id) : cancelJob.mutateAsync(id),
    onSuccess: refresh,
  })
  const again = useMutation({
    mutationFn: async (only_failed: boolean) =>
      hosted
        ? runsApi.rerun(id, { only_failed, fresh })
        : rerunJob.mutateAsync(id),
    onSuccess: (next: { id: string }) => {
      qc.invalidateQueries({ queryKey: ['hosted-runs'] })
      nav(`/runs/${next.id}${keepFrom}`)
    },
  })

  // Opened from a record (`?from=<its id>`): the trail runs down to that
  // record, a click back to its Runs tab; otherwise it sits under Runs.
  const [params] = useSearchParams()
  const from = params.get('from')
  const { data: origin } = useRecord(from)
  const { data: originCollection } = useCollection(origin?.dataset_id ?? '')
  const keepFrom = from ? `?from=${encodeURIComponent(from)}` : ''
  const crumbs = origin
    ? recordTrail(originCollection, [...(origin.ancestors ?? []), origin]).map(
        (crumb, i, all) =>
          i === all.length - 1
            ? { ...crumb, to: `/records/${origin.id}?tab=runs` }
            : crumb,
      )
    : [{ label: 'Runs', to: '/runs' }]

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
  const canStop = hosted ? run.can_cancel && live : live
  const canAgain = hosted ? run.can_rerun && !live : !live
  const wf = (Array.isArray(workflows) ? workflows : []).find(
    (w) => w.name === run.workflow,
  )
  const cost = costText(run)
  const ended = !live
  const details = run.may_see_details !== false
  const actionError = (stop.error ?? again.error) as Error | null
  const steps = run.steps ?? []
  const hasStepLogs = steps.some(
    (st) => (st.log?.length ?? 0) > 0 || (st.notes?.length ?? 0) > 0,
  )
  return (
    <Page
      breadcrumbs={[...crumbs, { label: `Run ${run.id.slice(0, 8)}` }]}
      title={
        wf ? (
          <Link
            to={`/workflows/${encodeURIComponent(wf.stem)}`}
            className="hover:underline"
          >
            {run.workflow}
          </Link>
        ) : (
          run.workflow
        )
      }
      meta={
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <RunBadge run={run} />
          {live && run.step && (
            <span>
              {GLOSSARY.step} {run.step}
            </span>
          )}
          {live ? (
            <span>{formatElapsed(elapsedMs(run, now))}</span>
          ) : (
            run.duration_seconds != null && (
              <span>{formatElapsed(run.duration_seconds * 1000)}</span>
            )
          )}
          {run.started_by && <span>by {run.started_by}</span>}
          {run.trigger && (
            <span>
              {GLOSSARY.why}: {triggerText(run.trigger)}
            </span>
          )}
          {run.record_id && <RecordLink id={run.record_id} />}
          {cost && <span>{cost}</span>}
        </span>
      }
      action={
        canStop || canAgain ? (
          <div className="flex flex-wrap items-center gap-2">
            {canStop ? (
              <Button
                size="sm"
                variant="danger"
                disabled={stop.isPending}
                onClick={() => stop.mutate()}
              >
                {GLOSSARY.stop}
              </Button>
            ) : (
              <>
                <Button
                  size="sm"
                  disabled={again.isPending}
                  onClick={() => again.mutate(false)}
                >
                  {GLOSSARY.runAgain}
                </Button>
                {hosted && options.includes('fresh') && (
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
        ) : undefined
      }
    >
      {actionError && (
        <p role="alert" className="mb-3 text-sm text-danger">
          {actionError.message}
        </p>
      )}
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

      <h2 className="mb-2 text-sm font-semibold text-fg">Steps</h2>
      {steps.length > 0 ? (
        <RunSteps
          steps={steps}
          stem={wf?.stem}
          runId={details ? run.id : undefined}
          details={details}
        />
      ) : (
        <p className="mb-3 text-sm text-fg-muted">
          {live ? 'Waiting for the first step…' : 'No steps ran.'}
        </p>
      )}

      {ended && details && (
        <RunImpact runId={run.id} canUndo={!!run.can_undo} />
      )}

      <RunArtifacts
        runId={run.id}
        artifacts={(hosted ? run.artifacts : localArtifacts) ?? []}
      />

      {(run.error || warnings.length > 0 || failed.length > 0) && (
        <section aria-label="Problems" className="mb-4">
          <h2 className="mb-2 text-sm font-semibold text-fg">Problems</h2>
          {run.error && (
            <p className="mb-2 whitespace-pre-wrap break-words text-sm text-danger">
              {run.error}
            </p>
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
            <div aria-label="Failed records">
              <div className="mb-2 flex items-center gap-3">
                <h3 className="text-sm font-medium text-fg">
                  Failed records ({failed.length}
                  {failed.length >= 100 ? '+' : ''})
                </h3>
                {hosted && canAgain && options.includes('only_failed') && (
                  <Button
                    size="sm"
                    disabled={again.isPending}
                    onClick={() => again.mutate(true)}
                  >
                    {GLOSSARY.runAgainOnFailed}
                  </Button>
                )}
              </div>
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
            </div>
          )}
        </section>
      )}

      {(run.log || (live && !hasStepLogs)) && (
        <Disclosure summary="Full log" defaultOpen={live && !hasStepLogs}>
          <div className="p-3">
            <pre
              aria-label="Log"
              className="max-h-[60vh] overflow-auto rounded border border-border bg-canvas-inset p-3 font-mono text-xs"
            >
              {run.log || 'Waiting for output…'}
            </pre>
          </div>
        </Disclosure>
      )}
    </Page>
  )
}
