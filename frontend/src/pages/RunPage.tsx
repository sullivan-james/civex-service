import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { jobsApi, runsApi, type RunRow } from '../api/workflows'
import { Button, Disclosure, Page, ProgressBar } from '../components/ui'
import { ErrorState, LoadingState } from '../components/ui/States'
import RunSteps from '../components/jobs/RunSteps'
import RunRecords from '../components/jobs/RunRecords'
import RunImpact, { Undo } from '../components/jobs/RunImpact'
import RunArtifacts from '../components/jobs/RunArtifacts'
import RunWarnings from '../components/jobs/RunWarnings'
import RunStats from '../components/jobs/RunStats'
import { NotAllowed, ReviewBar } from '../components/jobs/RunSaving'
import { saveOf } from '../api/saveStage'
import { ApprovalBar } from '../components/jobs/ApprovalBar'
import { RecordLink } from '../components/records/RecordLink'
import { useCancelJob, useRerunJob, useWorkflows } from '../hooks/useWorkflows'
import { useRecord } from '../hooks/useRecords'
import { useFeatures } from '../hooks/useFeatures'
import { featureOn } from '../utils/features'
import { useCollection } from '../hooks/useCollections'
import { recordTrail } from '../utils/recordTrail'
import { GLOSSARY } from '../utils/glossary'
import { formatTimestamp } from '../utils/dates'
import { runnerTime } from '../utils/stepBuilt'
import { RunBadge } from './HostedRunsPage'
import {
  elapsedMs,
  formatElapsed,
  fraction,
  isActive,
  useNow,
} from './hostedRuns'
import {
  runStats,
  runTally,
  verdictText,
  whyText,
  type RunTally,
} from './runSummary'
import { livePoll } from '../hooks/useLiveUpdates'

const POLL_MS = 2000

/** "2.5 runner minutes (small)": what a host's run cost, when it says. */
/** How long the host keeps what each step got and gave: "Step details kept
 * until 16:29 (6 hours after the run)", or that they were removed. */
function keptText(
  hours: number,
  kept: boolean,
  finishedAt: string | null,
): string {
  const after = `${hours.toLocaleString()} hour${hours === 1 ? '' : 's'} after the run`
  if (!kept) return `Step details were removed ${after}.`
  if (!finishedAt) return `Step details are kept until ${after}.`
  const until = new Date(new Date(finishedAt).getTime() + hours * 3_600_000)
  return `Step details kept until ${formatTimestamp(until.toISOString(), {
    seconds: false,
  })} (${after}).`
}

function costText(run: RunRow): string {
  if (!run.minutes) return ''
  return `${runnerTime(run.minutes)} on runners${
    run.runner_class ? ` (${run.runner_class})` : ''
  }`
}

const TILES: [keyof RunTally, string, boolean][] = [
  ['created', 'Created', false],
  ['updated', 'Updated', false],
  ['unchanged', 'Unchanged', true],
  ['notSaved', 'Not saved', true],
  ['failed', 'Failed', true],
]

/** Created / updated / unchanged / not saved / failed; a tile that is not
 * known is left out, and the last three also when nothing is in them. */
function Tiles({ tally }: { tally: RunTally }) {
  const shown = TILES.filter(
    ([k, , hideZero]) => tally[k] != null && !(hideZero && tally[k] === 0),
  )
  if (shown.length === 0) return null
  return (
    <dl aria-label="Outcome" className="flex flex-wrap gap-2">
      {shown.map(([k, label]) => (
        <div
          key={k}
          className={`min-w-28 rounded-md border px-3 py-2 ${
            (k === 'failed' || k === 'notSaved') && tally[k]
              ? 'border-attention-muted bg-attention-subtle'
              : 'border-border'
          }`}
        >
          <dt className="text-xs font-medium uppercase tracking-wide text-fg-muted">
            {label}
          </dt>
          <dd className="text-xl font-semibold tabular-nums">
            {tally[k]!.toLocaleString()}
          </dd>
        </div>
      ))}
    </dl>
  )
}

const H2 = ({ children }: { children: React.ReactNode }) => (
  <h2 className="mb-2 text-sm font-semibold text-fg">{children}</h2>
)

/** One run, made here or by the host, read top to bottom: what it came to in
 * one sentence, its tiles, each step as a card (got → gave), each record it
 * ran on and what it changed, then its log, folded. Who, why, when and what it
 * cost sit quietly by the title. While it is going the page asks again every
 * couple of seconds. `hosted`: the host makes the runs, so stopping and
 * running again are the host's to allow. */
export default function RunPage({ hosted }: { hosted: boolean }) {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [fresh, setFresh] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const [pickedName, setPickedName] = useState<string | null>(null)
  const {
    data: run,
    error,
    isLoading,
  } = useQuery({
    queryKey: ['run', id],
    queryFn: () => runsApi.get(id),
    refetchInterval: (q) =>
      q.state.data && !isActive(q.state.data) ? false : livePoll(POLL_MS),
  })
  const live = !!run && isActive(run)
  const details = !!run && run.may_see_details !== false
  const now = useNow(live)
  const { data: workflows } = useWorkflows()
  // The workflow's page opens only where workflows are offered (on a host,
  // while the project's library is).
  const workflowsOpen = featureOn(useFeatures(), 'workflows')
  const { data: localArtifacts } = useQuery({
    queryKey: ['job-artifacts', id],
    queryFn: () => jobsApi.artifacts(id),
    enabled: !hosted && !!run && !live,
  })
  const { data: changes } = useQuery({
    queryKey: ['run-changes', id],
    queryFn: () => runsApi.changes(id),
    enabled: hosted && !!run && !live && details,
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
  const warnings = run.warnings ?? []
  const canStop = hosted ? run.can_cancel && live : live
  const canAgain = hosted ? run.can_rerun && !live : !live
  const wf = (Array.isArray(workflows) ? workflows : []).find(
    (w) => w.name === run.workflow,
  )
  const cost = costText(run)
  const actionError = (stop.error ?? again.error) as Error | null
  const steps = run.steps ?? []
  const hasStepLogs = steps.some(
    (st) => (st.log?.length ?? 0) > 0 || (st.notes?.length ?? 0) > 0,
  )
  const tally = runTally(run, changes)
  const fields = [...new Set((changes?.fields ?? []).map((x) => x.label))]
  const kept = run.flow_kept !== false
  const when = run.started_at ?? run.created_at
  const failedAgain =
    hosted &&
    canAgain &&
    options.includes('only_failed') &&
    (tally.failed ?? 0) > 0
  const records = hosted && details && steps.length > 0
  return (
    <Page
      breadcrumbs={[...crumbs, { label: `Run ${run.id.slice(0, 8)}` }]}
      title={
        wf && workflowsOpen ? (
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
          <span>
            {whyText(run)}
            {run.rerun_of && (
              <>
                {' from '}
                <Link
                  to={`/runs/${run.rerun_of}${keepFrom}`}
                  className="text-accent hover:underline"
                >
                  run {run.rerun_of.slice(0, 8)}
                </Link>
              </>
            )}
          </span>
          {run.workflow_version != null &&
            (wf && workflowsOpen ? (
              <Link
                to={`/workflows/${encodeURIComponent(wf.stem)}?tab=history&version=${run.workflow_version}`}
                className="text-accent hover:underline"
              >
                Version {run.workflow_version}
              </Link>
            ) : (
              <span>Version {run.workflow_version}</span>
            ))}
          {run.record_id && <RecordLink id={run.record_id} />}
          {when && <span>{formatTimestamp(when, { seconds: false })}</span>}
          {live ? (
            <span>{formatElapsed(elapsedMs(run, now))}</span>
          ) : (
            run.duration_seconds != null && (
              <span>{formatElapsed(run.duration_seconds * 1000)}</span>
            )
          )}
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
                {hosted && options.includes('fresh') && (
                  <label className="flex items-center gap-1.5 text-sm text-fg-muted">
                    <input
                      type="checkbox"
                      checked={fresh}
                      onChange={(e) => setFresh(e.target.checked)}
                    />
                    {GLOSSARY.runFresh}
                  </label>
                )}
                <Button
                  size="sm"
                  disabled={again.isPending}
                  onClick={() => again.mutate(false)}
                >
                  {GLOSSARY.runAgain}
                </Button>
              </>
            )}
          </div>
        ) : undefined
      }
    >
      <div className="flex max-w-5xl flex-col gap-6">
        <section aria-label="Verdict" className="flex flex-col gap-3">
          <p className="text-xl font-semibold text-fg">
            {verdictText(run, tally)}
          </p>
          {actionError && (
            <p role="alert" className="text-sm text-danger">
              {actionError.message}
            </p>
          )}
          {f != null && live && <ProgressBar fraction={f} label="Progress" />}
          <ApprovalBar run={run} />
          <ReviewBar run={run} />
          {!live && <Tiles tally={tally} />}
          <RunStats
            stats={runStats(run)}
            runnerClass={run.runner_class}
            live={live}
          />
          {run.error && run.status !== 'failed' && (
            <p className="whitespace-pre-wrap break-words text-sm text-danger">
              {run.error}
            </p>
          )}
          {run.error && run.status === 'failed' && run.error.includes('\n') && (
            <Disclosure summary="Why it failed">
              <pre className="whitespace-pre-wrap break-words p-3 text-xs text-danger">
                {run.error}
              </pre>
            </Disclosure>
          )}
          {warnings.length > 0 && (
            <Disclosure
              summary={`Warnings (${(run.warning_count || warnings.length).toLocaleString()})`}
            >
              <div className="p-3">
                <RunWarnings notes={warnings} />
              </div>
            </Disclosure>
          )}
        </section>

        <section aria-label="Steps">
          <div className="mb-2 flex flex-wrap items-baseline gap-x-3">
            <H2>Steps</H2>
            {picked && kept && (
              <span className="text-xs text-fg-muted">
                On <RecordLink id={picked} fallback={pickedName} />{' '}
                <Button
                  variant="link"
                  size="sm"
                  onClick={() => setPicked(null)}
                >
                  Show the whole run
                </Button>
              </span>
            )}
            {!picked && records && kept && run.flow_hours != null && (
              <span className="text-xs text-fg-muted">
                Pick a record below to see what each step got and gave on it.
              </span>
            )}
            {run.flow_hours != null && (
              <span className="text-xs text-fg-muted">
                {keptText(run.flow_hours, kept, run.finished_at)}
              </span>
            )}
          </div>
          {steps.length > 0 ? (
            <RunSteps
              steps={steps}
              stem={wf?.stem}
              runId={details ? run.id : undefined}
              details={details}
              record={kept ? picked : null}
              flowKept={kept}
              fields={fields}
              save={saveOf(changes)}
            />
          ) : (
            <p className="text-sm text-fg-muted">
              {live ? 'Waiting for the first step…' : 'No steps ran.'}
            </p>
          )}
        </section>

        {records ? (
          <section aria-label="What changed">
            <H2>What changed</H2>
            <RunRecords
              runId={run.id}
              live={live}
              selected={picked}
              onSelect={(id, name) => {
                setPicked(id)
                setPickedName(name ?? null)
              }}
              action={
                <>
                  {failedAgain && (
                    <Button
                      size="sm"
                      disabled={again.isPending}
                      onClick={() => again.mutate(true)}
                    >
                      {GLOSSARY.runAgainOnFailed}
                    </Button>
                  )}
                  {!live && run.can_undo && (
                    <span className="ml-auto">
                      <Undo runId={run.id} />
                    </span>
                  )}
                </>
              }
            />
          </section>
        ) : (
          !live &&
          details && <RunImpact runId={run.id} canUndo={!!run.can_undo} />
        )}
        {!saveOf(changes) && <NotAllowed run={run} />}

        <RunArtifacts
          runId={run.id}
          artifacts={(hosted ? run.artifacts : localArtifacts) ?? []}
        />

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
      </div>
    </Page>
  )
}
