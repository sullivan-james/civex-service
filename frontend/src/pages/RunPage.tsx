import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { jobsApi, runsApi, type RunRow } from '../api/workflows'
import {
  Badge,
  Button,
  Disclosure,
  Page,
  ProgressBar,
  Spinner,
} from '../components/ui'
import { ErrorState, LoadingState } from '../components/ui/States'
import RunSteps, { SetupDetail } from '../components/jobs/RunSteps'
import LiveLog from '../components/jobs/LiveLog'
import { RowList, StateIcon, rowTime } from '../components/jobs/RunRows'
import { SavePane } from '../components/jobs/RunSavePane'
import RunRecords from '../components/jobs/RunRecords'
import RunImpact, { Undo } from '../components/jobs/RunImpact'
import RunArtifacts from '../components/jobs/RunArtifacts'
import RunWarnings from '../components/jobs/RunWarnings'
import RunStats from '../components/jobs/RunStats'
import { ReviewBar } from '../components/jobs/RunSaving'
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
import { autoPick, notStarted, runRows, SAVE, SUMMARY } from './runRows'
const NOT_SAVED = /^[\d,]+ (rows?|files?) not saved/

const POLL_MS = 2000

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

/** "Queued · 12s" or "Waiting for a runner · 3m 05s": a run not yet on a
 * runner, in the header. */
function StageBadge({ run, now }: { run: RunRow; now: number }) {
  const since = run.stage_since ?? run.created_at
  return (
    <Badge>
      {run.stage === 'no_runner'
        ? 'No runner is online'
        : run.stage === 'waiting_for_runner'
          ? 'Waiting for a runner'
          : run.stage === 'gathering'
            ? run.preparing_total
              ? `Preparing · ${(run.preparing_done ?? 0).toLocaleString()} of ${run.preparing_total.toLocaleString()} records`
              : 'Preparing'
            : 'Queued'}
      {' · '}
      {formatElapsed(now - new Date(since).getTime())}
    </Badge>
  )
}

/** One run, made here or by the host, as a job page: a one-line header (its
 * workflow, where it stands, who started it, how long), then its rows on the
 * left (Summary, Set up environment, each step, Save changes), each with its
 * state and time, the one in progress picked and followed until the person
 * picks one, and on the right what the picked row is about: its log as it
 * grows. While it is going the page asks again every couple of seconds.
 * `hosted`: the host makes the runs, so stopping and running again are the
 * host's to allow. */
export default function RunPage({ hosted }: { hosted: boolean }) {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [fresh, setFresh] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const [pickedName, setPickedName] = useState<string | null>(null)
  // The row the person clicked; until then the page follows the run.
  const [chosen, setChosen] = useState<string | null>(null)
  const [followed, setFollowed] = useState<string | undefined>(undefined)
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
    enabled:
      !!run && !live && details && (hosted || (run.not_allowed_count ?? 0) > 0),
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

  const rows = useMemo(() => (run ? runRows(run) : []), [run])
  const auto = run ? autoPick(rows, !live, followed) : SUMMARY
  // The row followed so far, so a pause between two steps keeps it.
  if (auto !== followed) setFollowed(auto)

  if (isLoading) return <Page breadcrumbs={crumbs} loading={<LoadingState />} />
  if (error || !run)
    return (
      <Page
        breadcrumbs={crumbs}
        error={<ErrorState message={error ? error.message : 'Run not found'} />}
      />
    )

  const shown = chosen && rows.some((r) => r.id === chosen) ? chosen : auto
  const row = rows.find((r) => r.id === shown) ?? rows[0]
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
  const tally = runTally(run, changes)
  const fields = [...new Set((changes?.fields ?? []).map((x) => x.label))]
  const kept = run.flow_kept !== false
  const when = run.started_at ?? run.created_at
  // Stopped in its setup: nothing after it ran, so running again is setting
  // up again (the lines that did set up are reused).
  const setupFailed =
    hosted &&
    run.status === 'failed' &&
    steps.some(
      (s) =>
        s.status === 'failed' &&
        (s.built?.setup ?? []).some(
          (c) => c.exit_code != null && c.exit_code !== 0,
        ),
    )
  const failedAgain =
    hosted &&
    canAgain &&
    !setupFailed &&
    options.includes('only_failed') &&
    (tally.failed ?? 0) > 0
  const records = hosted && details && steps.length > 0
  const refused = run.not_allowed_count ?? 0
  const allowAt =
    wf && workflowsOpen
      ? `/workflows/${encodeURIComponent(wf.stem)}?tab=settings&page=permissions`
      : undefined
  const time = rowTime(row, now)

  const summary = (
    <div className="flex flex-col gap-5">
      <section aria-label="Verdict" className="flex flex-col gap-3">
        <p className="text-lg font-semibold text-fg">
          {verdictText(run, tally)}
        </p>
        {f != null && live && <ProgressBar fraction={f} label="Progress" />}
        <ApprovalBar run={run} />
        <ReviewBar run={run} />
        {refused > 0 && !live && (
          <p
            role="note"
            className="rounded-md border border-attention-muted bg-attention-subtle px-3 py-2 text-sm"
          >
            {refused.toLocaleString()} not allowed: the workflow may not make
            them.{' '}
            <Button variant="link" size="sm" onClick={() => setChosen(SAVE)}>
              See which
            </Button>
          </p>
        )}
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
          <section aria-label="Why it failed" className="flex flex-col gap-1">
            <h2 className="text-sm font-semibold text-fg">Why it failed</h2>
            <pre className="whitespace-pre-wrap break-words rounded-md border border-danger-muted bg-danger-subtle p-3 text-xs text-danger">
              {run.error}
            </pre>
          </section>
        )}
        {warnings.length > 0 && (
          <section className="flex flex-col gap-1">
            <h2 className="text-sm font-semibold text-fg">
              {(run.warning_count || warnings.length) === 1
                ? 'A warning'
                : `${(run.warning_count || warnings.length).toLocaleString()} warnings`}
            </h2>
            <RunWarnings notes={warnings} />
          </section>
        )}
      </section>
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-fg-muted">
        {run.rerun_of && (
          <div>
            <dt className="inline">Again from </dt>
            <dd className="inline">
              <Link
                to={`/runs/${run.rerun_of}${keepFrom}`}
                className="text-accent hover:underline"
              >
                run {run.rerun_of.slice(0, 8)}
              </Link>
            </dd>
          </div>
        )}
        {run.workflow_version != null && (
          <div>
            {wf && workflowsOpen ? (
              <Link
                to={`/workflows/${encodeURIComponent(wf.stem)}?tab=history&version=${run.workflow_version}`}
                className="text-accent hover:underline"
              >
                Version {run.workflow_version}
              </Link>
            ) : (
              <span>Version {run.workflow_version}</span>
            )}
          </div>
        )}
        {run.record_id && (
          <div>
            <dt className="inline">On </dt>
            <dd className="inline">
              <RecordLink id={run.record_id} />
            </dd>
          </div>
        )}
        {when && (
          <div>
            <dt className="inline">Started </dt>
            <dd className="inline">
              {formatTimestamp(when, { seconds: false })}
            </dd>
          </div>
        )}
        {cost && <div>{cost}</div>}
      </dl>
      <RunArtifacts
        runId={run.id}
        artifacts={(hosted ? run.artifacts : localArtifacts) ?? []}
      />
      {records ? (
        <section aria-label="What changed">
          <H2>What changed</H2>
          <RunRecords
            runId={run.id}
            live={live}
            selected={picked}
            onSelect={(rid, name) => {
              setPicked(rid)
              setPickedName(name ?? null)
              // What each step got and gave on it: from the first step.
              const first = rows.find((r) => r.kind === 'step')
              if (rid && first) setChosen(first.id)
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
      {run.log &&
        // Open while it goes, and when no step has a log of its own.
        (live || steps.length === 0 ? (
          <section aria-label="Run log" className="flex flex-col gap-2">
            <H2>Log</H2>
            <LiveLog lines={run.log.split('\n')} />
          </section>
        ) : (
          <Disclosure summary="Full log">
            <div className="p-3">
              <LiveLog lines={run.log.split('\n')} />
            </div>
          </Disclosure>
        ))}
    </div>
  )

  const onRecord = row.kind === 'step' && picked && kept && (
    <p className="text-xs text-fg-muted">
      On <RecordLink id={picked} fallback={pickedName} />{' '}
      <Button variant="link" size="sm" onClick={() => setPicked(null)}>
        Show the whole run
      </Button>
    </p>
  )

  const pane =
    row.kind === 'summary' ? (
      summary
    ) : row.kind === 'setup' ? (
      <div className="flex flex-col gap-3">
        {row.state === 'running' && (
          <p className="flex items-center gap-2 text-sm text-fg-muted">
            <Spinner /> Setting up the environment…
          </p>
        )}
        {row.step ? (
          <SetupDetail steps={steps} />
        ) : (
          row.state !== 'running' && (
            <p className="text-sm text-fg-muted">
              {row.state === 'waiting' ? 'Not started.' : 'Nothing to show.'}
            </p>
          )
        )}
      </div>
    ) : row.kind === 'save' ? (
      <div className="flex flex-col gap-4">
        <SavePane
          run={run}
          changes={changes}
          unchanged={tally.unchanged}
          allowAt={allowAt}
        />
        {row.step && !live && (
          <RunSteps
            steps={steps}
            stem={wf?.stem}
            runId={details ? run.id : undefined}
            details={details}
            record={kept ? picked : null}
            flowKept={kept}
            fields={fields}
            only={row.step.step_id}
          />
        )}
      </div>
    ) : (
      <div className="flex flex-col gap-3">
        {onRecord}
        {row.step && (
          <RunWarnings
            notes={warnings.filter(
              (n) =>
                n.step === row.step?.step_id &&
                // what the step left out is listed in full just below
                !(
                  (row.step?.problems ?? []).length > 0 &&
                  NOT_SAVED.test(n.message)
                ),
            )}
          />
        )}
        {row.step && (
          <RunSteps
            steps={steps}
            stem={wf?.stem}
            runId={details ? run.id : undefined}
            details={details}
            record={kept ? picked : null}
            flowKept={kept}
            fields={fields}
            only={row.step.step_id}
          />
        )}
        {run.flow_hours != null && (
          <p className="text-xs text-fg-muted">
            {keptText(run.flow_hours, kept, run.finished_at)}
          </p>
        )}
      </div>
    )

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
          {notStarted(run) ? (
            <StageBadge run={run} now={now} />
          ) : (
            <RunBadge run={run} />
          )}
          <span>{whyText(run)}</span>
          {live ? (
            <span className="tabular-nums">
              {formatElapsed(elapsedMs(run, now))}
            </span>
          ) : (
            run.duration_seconds != null && (
              <span>{formatElapsed(run.duration_seconds * 1000)}</span>
            )
          )}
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
                  {setupFailed ? GLOSSARY.setUpAgain : GLOSSARY.runAgain}
                </Button>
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
      <div className="flex flex-col gap-4 md:flex-row md:items-start">
        <nav
          aria-label="Run"
          className="shrink-0 overflow-hidden rounded-md border border-border bg-canvas md:sticky md:top-4 md:w-64"
        >
          <RowList
            rows={rows}
            picked={row.id}
            now={now}
            onPick={(rid) => setChosen(rid)}
            before={run.after}
            after={run.then}
          />
        </nav>
        <section
          aria-label={row.label}
          className="flex min-w-0 flex-1 flex-col gap-4 rounded-md border border-border bg-canvas p-4"
        >
          <header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border-muted pb-3">
            <StateIcon state={row.state} />
            <h2 className="text-base font-semibold text-fg">{row.label}</h2>
            {row.detail && (
              <span className="text-sm text-fg-muted">{row.detail}</span>
            )}
            {time && (
              <span className="ml-auto text-sm tabular-nums text-fg-muted">
                {time}
              </span>
            )}
          </header>
          {pane}
        </section>
      </div>
    </Page>
  )
}
