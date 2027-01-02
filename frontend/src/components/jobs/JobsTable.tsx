import { paging, sorting } from '../../lib/lists'
import { countOf, pluralise } from '../../lib/utils'
import { useCallback, useMemo, useState } from 'react'
import { useListParams } from '../../hooks/useListParams'
import { useBulkSelection } from '../../hooks/useBulkSelection'
import {
  useCancelJob,
  useDeleteJobs,
  useFailureGroups,
  useJobsPaged,
  useRerunJob,
  useRerunJobs,
  useRunFilterFields,
  useWorkflows,
} from '../../hooks/useWorkflows'
import { useSchemas } from '../../hooks/useSchemas'
import {
  type FailureGroup,
  type RerunResult,
  type RunPick,
  type WorkflowJob,
} from '../../api/workflows'
import type { FilterTreeWire } from '../../utils/filterTree'
import { FilterControls } from '../explorer/FilterControls'
import { SelectionBar } from '../explorer/SelectionBar'
import { FailureGroups } from './FailureGroups'
import {
  RUN_LIST,
  allOf,
  failureGroupFilter,
  legacyRunFilter,
  runFilterFields,
  truncate,
  withCondition,
  withoutFields,
} from '../../utils/runFilter'
import {
  DataTable,
  type DataTableColumn,
  Badge,
  Button,
  ConfirmDialog,
  ListToolbar,
  Pagination,
  Problem,
} from '../ui'
import { RefreshCw, Trash2, X } from '../ui/icons'
import { RecordLink } from '../records/RecordLink'
import JobStatusBadge from './JobStatusBadge'
import {
  LONG_CHAIN,
  causedBy,
  FAILURE_KINDS,
  explainFailure,
  runProblems,
  summarizeRun,
  watchedChanges,
} from '../../utils/runNarrative'
import { formatTimestamp } from '../../utils/dates'
import { triggerText } from '../../utils/startsText'

function duration(job: WorkflowJob): string {
  if (!job.started_at) return '—'
  const end = job.finished_at ? new Date(job.finished_at) : new Date()
  const secs = (end.getTime() - new Date(job.started_at).getTime()) / 1000
  return secs < 60 ? `${secs.toFixed(1)}s` : `${(secs / 60).toFixed(1)}m`
}

/** What this run did, condensed to a line under its status. */
function WhatHappened({ job }: { job: WorkflowJob }) {
  if (job.status === 'failed') {
    // The run's own message, cut to a line (the whole of it is the tooltip and
    // the run's page), with the step it came from: "an unexpected error" tells
    // a person nothing they can act on.
    const message = job.error_details?.message ?? job.error
    const step = job.error_details?.step
    return (
      <span className="block max-w-sm text-danger" title={message ?? undefined}>
        {message
          ? `${step ? `${step}: ` : ''}${truncate(message)}`
          : explainFailure(job.error_details).headline}
      </span>
    )
  }
  if (job.status === 'cancelled')
    return <span className="text-fg-subtle">Stopped</span>
  if (job.status === 'pending' || job.status === 'running') return null
  const warned = (job.warnings ?? []).find((w) => w.level === 'warn')
  if (job.status === 'completed' && warned)
    return (
      <span className="block max-w-sm text-fg-muted" title={warned.message}>
        {truncate(warned.message)}
      </span>
    )
  const summary = summarizeRun(job)
  return summary.length === 0 ? (
    <span className="text-fg-subtle">No records changed</span>
  ) : (
    <span>{summary.join(', ')}</span>
  )
}

/** When a run was made, and how long it took. */
function When({ job }: { job: WorkflowJob }) {
  return (
    <div className="whitespace-nowrap">
      <div className="text-xs text-fg-muted">
        {formatTimestamp(job.created_at, { seconds: false })}
      </div>
      {job.started_at && (
        <div className="text-xs text-fg-subtle">{duration(job)}</div>
      )}
    </div>
  )
}

/** What started a run: the event, the field(s) that changed, and -- when
 * another run's save started it -- which workflow that was. */
function Trigger({ job }: { job: WorkflowJob }) {
  const fields = watchedChanges(job).map((c) => c.field)
  const cause = causedBy(job)
  return (
    <div className="flex flex-col items-start gap-0.5">
      <Badge variant="default">{triggerText(job.trigger)}</Badge>
      {fields.length > 0 && (
        <span className="font-mono text-xs text-fg-muted">
          {fields.join(', ')}
        </span>
      )}
      {cause && (
        <span
          className={`text-xs ${job.depth >= LONG_CHAIN ? 'text-attention' : 'text-fg-subtle'}`}
        >
          by {cause.workflow ?? 'another run'}
          {job.depth >= LONG_CHAIN && ` · chain of ${job.depth}`}
        </span>
      )}
    </div>
  )
}

interface Props {
  /** Only runs triggered by this record (the record page's Runs tab). */
  recordId?: string
  /** Prefix for this table's address parameters, when a page has more than
   * one list. */
  ns?: string
}

export default function JobsTable({ recordId, ns = '' }: Props) {
  // Filtering is the records explorer's: the same chips, the same builder,
  // over run fields, held in the address as `filter`. The old `status`,
  // `trigger` and `workflow` parameters still open, as the filter they mean.
  const list = useListParams(ns, ['filter', 'status', 'trigger', 'workflow'])
  const filter = useMemo<FilterTreeWire | null>(() => {
    if (list.picks.filter) {
      try {
        const parsed = JSON.parse(list.picks.filter)
        if (parsed && typeof parsed === 'object') return parsed
      } catch {
        /* a mangled address filters nothing */
      }
      return null
    }
    return legacyRunFilter(list.picks)
  }, [list.picks])
  const setFilter = (wire: FilterTreeWire | null) =>
    list.set({
      filter: wire ? JSON.stringify(wire) : '',
      status: '',
      trigger: '',
      workflow: '',
    })

  const { jobs, total, isLoading, isFetching, error } = useJobsPaged(
    list.page,
    list.size,
    undefined,
    recordId,
    { filter, search: list.q || undefined, sort: list.sortParam },
  )
  const rerun = useRerunJob()
  const rerunMany = useRerunJobs()
  const deleteMany = useDeleteJobs()
  const cancel = useCancelJob()
  const { data: workflows } = useWorkflows()
  const { data: schemas } = useSchemas()
  const { data: runFields } = useRunFilterFields()
  // The runs ticked for a bulk action, as every paged list has them: rows, a
  // shift-click range, the page, or "all N matching". Cleared when the list
  // shows other rows.
  const pageIds = useMemo(() => (jobs.data ?? []).map((j) => j.id), [jobs.data])
  const bulk = useBulkSelection(
    pageIds,
    JSON.stringify([
      filter,
      list.q,
      list.page,
      list.size,
      list.sortParam,
      recordId,
    ]),
  )
  const ticked = bulk.count(total)
  const [outcome, setOutcome] = useState<RerunResult | null>(null)
  const [confirmAll, setConfirmAll] = useState(false)
  // Which runs a delete is waiting to be confirmed for: the ticked ones, or
  // every run the filter matches.
  const [confirmDelete, setConfirmDelete] = useState<
    'selected' | 'matching' | null
  >(null)
  const [deleted, setDeleted] = useState<number | null>(null)

  const fields = useMemo(
    () =>
      runFilterFields(runFields, {
        workflow: [...new Set((workflows ?? []).map((w) => w.name))].sort(),
        schema: (schemas ?? []).map((s) => s.name).sort(),
        error_kind: [...FAILURE_KINDS].sort(),
      }),
    [runFields, workflows, schemas],
  )

  // On a record's page every count and every bulk action is about that record's
  // runs. The list is scoped by `recordId`; anything sent as a filter has to
  // say so itself, or it would reach every run in the project that matches.
  const recordScope = useMemo<FilterTreeWire | null>(
    () => (recordId ? { field: 'record', op: 'eq', value: recordId } : null),
    [recordId],
  )
  const scoped = useCallback(
    (wire: FilterTreeWire | null): FilterTreeWire | null =>
      allOf(...[recordScope, wire].filter((t): t is FilterTreeWire => !!t)),
    [recordScope],
  )

  // Why the runs in view failed, for whatever the filter covers.
  const { data: groups } = useFailureGroups(
    useMemo(() => scoped(filter), [scoped, filter]),
  )
  const lookingAtFailures = JSON.stringify(filter ?? {}).includes('"failed"')

  // Every run the list shows: its filter (with the record's scope) and its
  // search, or all of them when nothing narrows it.
  const matching = useMemo<RunPick>(() => {
    const where = scoped(filter)
    const search = list.q || undefined
    if (!where && !search) return { every: true }
    return { filter: where ?? undefined, search }
  }, [scoped, filter, list.q])
  const narrowed = !('every' in matching)
  const picked: RunPick = bulk.allMatching
    ? matching
    : { ids: [...bulk.selected] }

  function done(result: RerunResult) {
    setOutcome(result)
    setDeleted(null)
    bulk.clear()
  }
  function askRerunAll() {
    rerunMany.reset()
    setConfirmAll(true)
  }
  function askDelete(which: 'selected' | 'matching') {
    deleteMany.reset()
    setConfirmDelete(which)
  }
  function rerunSelected() {
    if (bulk.allMatching) askRerunAll()
    else rerunMany.mutate(picked, { onSuccess: done })
  }
  function rerunMatching(which: FilterTreeWire) {
    rerunMany.mutate({ filter: scoped(which)! }, { onSuccess: done })
  }
  function deleteRuns() {
    deleteMany.mutate(confirmDelete === 'selected' ? picked : matching, {
      onSuccess: (r) => {
        setDeleted(r.deleted)
        setOutcome(null)
        bulk.clear()
        setConfirmDelete(null)
      },
    })
  }
  // Why a run could not be stopped or repeated: a repeat of many says so in
  // the dialog or the selection's bar while one of those is up.
  const actionError =
    cancel.error ??
    rerun.error ??
    (confirmAll || ticked > 0 ? null : rerunMany.error)
  const deleteCount = confirmDelete === 'selected' ? ticked : total
  // One failure group: its runs, alongside whatever else narrowed the list
  // (a time window, say), replacing what said otherwise about the same things.
  const groupScope = (g: FailureGroup) =>
    withCondition(
      withoutFields(filter, ['status', 'workflow', 'error_kind', 'error']),
      failureGroupFilter(g),
    )

  // Announce a run's completion once, when it transitions out of
  // pending/running — not on every poll while it's still in flight. Detected
  // during render (see the prevFilters pattern above) rather than an effect,
  // so it settles in the same pass instead of scheduling an extra render.
  const [previousStatuses, setPreviousStatuses] = useState<
    Record<string, WorkflowJob['status']>
  >({})
  const [completionAnnouncement, setCompletionAnnouncement] = useState('')

  if (jobs.data) {
    const finished: WorkflowJob[] = []
    const nextStatuses: Record<string, WorkflowJob['status']> = {}
    for (const job of jobs.data) {
      nextStatuses[job.id] = job.status
      const prevStatus = previousStatuses[job.id]
      if (
        (prevStatus === 'pending' || prevStatus === 'running') &&
        (job.status === 'completed' || job.status === 'failed')
      ) {
        finished.push(job)
      }
    }
    if (
      jobs.data.some((job) => previousStatuses[job.id] !== job.status) ||
      Object.keys(previousStatuses).length !== jobs.data.length
    ) {
      setPreviousStatuses(nextStatuses)
    }
    if (finished.length === 1) {
      setCompletionAnnouncement(
        `${finished[0].workflow_name} ${finished[0].status}.`,
      )
    } else if (finished.length > 1) {
      const completed = finished.filter((j) => j.status === 'completed').length
      const failed = finished.filter((j) => j.status === 'failed').length
      const parts = []
      if (completed) parts.push(`${completed} completed`)
      if (failed) parts.push(`${failed} failed`)
      setCompletionAnnouncement(
        `${finished.length} runs finished: ${parts.join(', ')}.`,
      )
    }
  }

  const liveRegion = (
    <span role="status" aria-live="polite" className="sr-only">
      {completionAnnouncement}
    </span>
  )

  // Five columns, not nine: the run's own id and its schema are on the run
  // (the row opens it), the record's schema sits under its name, and the time
  // carries the duration.
  const columns: DataTableColumn<WorkflowJob>[] = [
    {
      key: 'workflow_name',
      header: 'Workflow',
      sortable: true,
      render: (job) => (
        <span className="font-medium text-fg">{job.workflow_name}</span>
      ),
    },
    ...(recordId
      ? []
      : [
          {
            key: 'record_id',
            header: 'Record',
            render: (job: WorkflowJob) => (
              <div className="min-w-0">
                <RecordLink id={job.record_id} />
                <div className="text-xs text-fg-subtle">{job.schema_name}</div>
              </div>
            ),
          },
        ]),
    {
      key: 'trigger',
      header: 'Started by',
      sortable: true,
      render: (job) => <Trigger job={job} />,
    },
    {
      key: 'status',
      header: 'Result',
      sortable: true,
      render: (job) => (
        <div className="flex flex-col items-start gap-0.5">
          <JobStatusBadge
            status={job.status}
            problems={runProblems(job).total}
            warnings={job.warning_count ?? 0}
            notAllowed={job.not_allowed_count ?? 0}
          />
          <span className="text-xs">
            <WhatHappened job={job} />
          </span>
        </div>
      ),
    },
    {
      key: 'created_at',
      header: 'When',
      sortable: true,
      render: (job) => <When job={job} />,
    },
  ]

  return (
    <div aria-busy={isFetching} className="space-y-3">
      {liveRegion}
      <ListToolbar
        search={{
          value: list.q,
          label: 'Search runs',
          onChange: (q) => list.set({ q }),
        }}
      />
      <FilterControls
        wire={filter}
        fields={fields}
        listedSchema={RUN_LIST}
        onChange={setFilter}
      />
      {groups && (
        <FailureGroups
          groups={groups}
          open={lookingAtFailures}
          rerunning={rerunMany.isPending}
          onShow={(g) => setFilter(groupScope(g))}
          onRerun={(g) => rerunMatching(groupScope(g))}
        />
      )}
      {filter && total > 0 && ticked === 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
          {total.toLocaleString()} {total === 1 ? 'run matches' : 'runs match'}
          <Button
            size="sm"
            disabled={rerunMany.isPending}
            onClick={askRerunAll}
          >
            <RefreshCw size={12} /> Re-run all {total.toLocaleString()}…
          </Button>
          <Button
            size="sm"
            disabled={deleteMany.isPending}
            onClick={() => askDelete('matching')}
          >
            <Trash2 size={12} /> Delete all {total.toLocaleString()}…
          </Button>
        </div>
      )}
      {confirmDelete && (
        <ConfirmDialog
          title={`Delete ${countOf(deleteCount, 'run')}`}
          body={
            <p>
              A waiting run never starts, a running one stops before its next
              step, and a finished one is removed with its log. What a run
              already changed in records stays, in their history.
            </p>
          }
          confirmLabel={`Delete ${deleteCount.toLocaleString()}`}
          variant="danger"
          isPending={deleteMany.isPending}
          error={deleteMany.error}
          onClose={() => setConfirmDelete(null)}
          onConfirm={deleteRuns}
        />
      )}
      {confirmAll && narrowed && (
        <ConfirmDialog
          title={`Re-run ${countOf(total, 'run')}`}
          body={
            <p>
              Queues a new run of each of the {total.toLocaleString()} runs that
              match, on the same record with the same input.
              {total > 1000 && ' Only the newest 1,000 are queued at once.'}
            </p>
          }
          confirmLabel={`Re-run ${Math.min(total, 1000).toLocaleString()}`}
          isPending={rerunMany.isPending}
          error={rerunMany.error}
          onClose={() => {
            rerunMany.reset()
            setConfirmAll(false)
          }}
          onConfirm={() =>
            rerunMany.mutate(matching, {
              onSuccess: (r) => {
                done(r)
                setConfirmAll(false)
              },
            })
          }
        />
      )}
      <SelectionBar
        selectedCount={bulk.selected.size}
        pageCount={pageIds.length}
        total={total}
        allMatching={bulk.allMatching}
        onSelectAllMatching={bulk.selectAllMatching}
        onDelete={() => askDelete('selected')}
        deleting={deleteMany.isPending}
        actions={
          <>
            {(narrowed || !bulk.allMatching) && (
              <Button
                size="sm"
                variant="primary"
                disabled={rerunMany.isPending}
                onClick={rerunSelected}
              >
                <RefreshCw
                  size={12}
                  className={rerunMany.isPending ? 'animate-spin' : ''}
                />
                {rerunMany.isPending
                  ? 'Re-running…'
                  : `Re-run ${ticked.toLocaleString()}${bulk.allMatching ? '…' : ''}`}
              </Button>
            )}
            <Button size="sm" variant="link" onClick={bulk.clear}>
              Clear selection
            </Button>
            {rerunMany.isError && !confirmAll && (
              <span role="alert" className="text-xs text-danger">
                {rerunMany.error.message}
              </span>
            )}
          </>
        }
      />
      {deleted !== null && ticked === 0 && (
        <p
          role="status"
          className="flex items-center gap-2 text-sm text-fg-muted"
        >
          Deleted {pluralise(deleted, 'run')}.
          <Button size="sm" variant="link" onClick={() => setDeleted(null)}>
            Dismiss
          </Button>
        </p>
      )}
      {outcome && ticked === 0 && (
        <p
          role="status"
          className="flex flex-wrap items-center gap-2 text-sm text-fg-muted"
        >
          Queued {pluralise(outcome.started.length, 'run')}.
          {outcome.skipped.length > 0 &&
            ` ${outcome.skipped.length} couldn't be repeated: ${[
              ...new Set(outcome.skipped.map((k) => k.reason)),
            ].join(' ')}`}
          <Button size="sm" variant="link" onClick={() => setOutcome(null)}>
            Dismiss
          </Button>
        </p>
      )}
      <Problem of={actionError} />
      {jobs.data && <Problem of={error} />}
      <DataTable
        dense
        layout="auto"
        // From a record's own Runs tab, the run remembers the record, so its
        // breadcrumb leads back up to it.
        rowHref={(job) =>
          recordId
            ? `/runs/${job.id}?from=${encodeURIComponent(recordId)}`
            : `/runs/${job.id}`
        }
        selection={{
          ...bulk.table,
          allLabel: 'Select all runs on this page',
          rowLabel: (id) => {
            const job = (jobs.data ?? []).find((j) => j.id === id)
            return `Select the ${job?.workflow_name ?? ''} run`
          },
        }}
        {...sorting(list)}
        columns={columns}
        rows={jobs.data ?? []}
        getRowId={(job) => job.id}
        isLoading={isLoading}
        // (a failed refresh keeps the runs, with the reason above)
        error={jobs.data ? undefined : error?.message}
        emptyTitle={list.q || filter ? 'No runs match' : 'No runs yet'}
        actions={(job) => (
          <span className="inline-flex gap-1">
            {(job.status === 'pending' || job.status === 'running') && (
              <Button
                size="sm"
                variant="default"
                disabled={cancel.isPending}
                onClick={() => {
                  rerun.reset()
                  cancel.mutate(job.id)
                }}
                title="Cancel this run"
                aria-label={`Cancel the ${job.workflow_name} run`}
              >
                <X size={12} />
              </Button>
            )}
            <Button
              size="sm"
              variant="default"
              disabled={rerun.isPending}
              onClick={() => {
                cancel.reset()
                rerun.mutate(job.id)
              }}
              title="Rerun"
              aria-label={`Rerun ${job.workflow_name}`}
            >
              <RefreshCw size={12} />
            </Button>
          </span>
        )}
        actionsLabel="Actions"
        actionsWidth="96px"
      />
      <Pagination {...paging(list, total)} />
    </div>
  )
}
