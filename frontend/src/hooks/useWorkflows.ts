import { useAsked } from './useAsked'
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import {
  automationApi,
  jobsApi,
  workflowsApi,
  type MadeUpRecord,
  type FolderChoice,
  type RunQuery,
  type TrialLive,
  type TrialStage,
  type WorkflowJob,
} from '../api/workflows'
import type { FilterTreeWire } from '../utils/filterTree'
import type { RecordSelection } from '../api/records'
import type { FileRef } from '../api/files'
import { livePoll } from './useLiveUpdates'
import { useAction, useToldAction } from './useAction'

/** After anything that queues, finishes or stops runs: the lists, and the status
 * bar's tracker at once, instead of whenever it next polls (idle, that is every
 * 15 seconds, long enough for a bulk start to go unseen). */
const RUNS = ['jobs', 'hosted-runs', 'automation']

export function useWorkflows() {
  return useQuery({ queryKey: ['workflows'], queryFn: workflowsApi.list })
}

export const useWorkflow = (stem: string) =>
  useAsked(['workflows'], stem, workflowsApi.get)

export const useSaveWorkflow = () =>
  useToldAction(
    (v: { stem: string; content: string; baseVersion?: number | null }) =>
      workflowsApi.save(v.stem, v.content, v.baseVersion),
    {
      stale: ['workflows'],
      said: (saved) => `Workflow "${saved.name}" saved`,
    },
  )

export const useSetWorkflowEnabled = () =>
  useToldAction(
    (v: { stem: string; enabled: boolean }) =>
      workflowsApi.setEnabled(v.stem, v.enabled),
    {
      stale: ['workflows'],
      said: (saved) =>
        saved.enabled
          ? `“${saved.name}” is on: it starts by itself.`
          : `“${saved.name}” is off: it runs only when started by hand.`,
    },
  )

export const useDeleteWorkflow = () =>
  useToldAction(
    (v: { stem: string; force?: boolean }) =>
      workflowsApi.delete(v.stem, v.force),
    {
      stale: ['workflows'],
      said: (_, { stem }) => `Workflow "${stem}" deleted`,
    },
  )

export const useRunWorkflow = () =>
  useAction(
    (v: {
      name: string
      recordId: string
      values?: Record<string, unknown>
      inputs?: Record<string, FileRef[]>
    }) => workflowsApi.run(v.name, v.recordId, v.values, v.inputs),
    { stale: RUNS },
  )

/** Run one workflow on several records at once. */
export const useRunWorkflowOnMany = () =>
  useAction(
    (v: {
      name: string
      selection: RecordSelection
      values?: Record<string, unknown>
    }) => workflowsApi.runMany(v.name, v.selection, v.values),
    { stale: RUNS },
  )

export const useRunWorkflowWithFiles = () =>
  useAction(
    (v: {
      name: string
      recordId: string
      fileInputs: Record<string, File[]>
      folders?: Record<string, FolderChoice>
      values?: Record<string, unknown>
    }) =>
      workflowsApi.runWithFiles(
        v.name,
        v.recordId,
        v.fileInputs,
        v.folders,
        v.values,
      ),
    { stale: RUNS },
  )

export function useJobs(status?: string, recordId?: string) {
  return useQuery({
    queryKey: ['jobs', status, recordId],
    queryFn: () => jobsApi.list(status, recordId),
    refetchInterval: (query) => {
      const jobs = query.state.data as WorkflowJob[] | undefined
      // Fast poll while jobs are active; slow baseline so newly-triggered
      // jobs (e.g. from record create/update hooks) appear without a manual refresh.
      return livePoll(
        jobs?.some((j) => j.status === 'pending' || j.status === 'running')
          ? 2000
          : 5000,
      )
    },
  })
}

export function useJobsPaged(
  page: number,
  pageSize: number,
  status?: string,
  recordId?: string,
  query?: RunQuery,
) {
  const offset = page * pageSize
  const jobs = useQuery({
    queryKey: ['jobs', 'paged', page, pageSize, status, recordId, query],
    queryFn: () =>
      jobsApi.list(status, recordId, offset, pageSize, undefined, query),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => {
      const data = query.state.data as WorkflowJob[] | undefined
      return livePoll(
        data?.some((j) => j.status === 'pending' || j.status === 'running')
          ? 2000
          : 5000,
      )
    },
  })
  const total = useQuery({
    queryKey: ['jobs', 'count', status, recordId, query],
    queryFn: () => jobsApi.count(status, recordId, undefined, query),
    placeholderData: keepPreviousData,
    refetchInterval: () => livePoll(5000),
  })
  return {
    jobs,
    total: total.data?.total ?? 0,
    isLoading: jobs.isLoading || total.isLoading,
    isFetching: jobs.isFetching || total.isFetching,
    error: jobs.error,
  }
}

export const useJobsAffectingRecord = (recordId: string) =>
  useAsked(['jobs', 'affecting'], recordId, (recordId) =>
    jobsApi.list(undefined, undefined, 0, 10, recordId),
  )

export function useActiveJobCount() {
  return useQuery({
    queryKey: ['jobs', 'count', 'active'],
    queryFn: async () => {
      const [r, p] = await Promise.all([
        jobsApi.count('running'),
        jobsApi.count('pending'),
      ])
      return { running: r.total, pending: p.total }
    },
    // This runs in the app shell on every page, so back off when idle;
    // the jobs mutations invalidate ['jobs'] and refresh it immediately.
    refetchInterval: (query) => {
      const counts = query.state.data
      return livePoll(
        counts && counts.running + counts.pending > 0 ? 3000 : 15_000,
      )
    },
  })
}

export const useRerunJob = () => useAction(jobsApi.rerun, { stale: RUNS })

export const useDrainJobs = () => useAction(jobsApi.drain, { stale: RUNS })

/** Repeat several runs at once (one request). */
export const useRerunJobs = () => useAction(jobsApi.rerunMany, { stale: RUNS })

/** Delete runs (one request): a waiting one never starts, a running one stops
 * before its next step. */
export const useDeleteJobs = () =>
  useAction(jobsApi.deleteMany, { stale: RUNS })

/** Not over until the lists have been read again (refused too: the run may
 * have just ended), so a run stopped can't be stopped a second time. */
export const useCancelJob = () =>
  useAction(jobsApi.cancel, { reload: RUNS, always: true })

/** The fields a run filter may test, from the server. */
export function useRunFilterFields() {
  return useQuery({
    queryKey: ['jobs', 'filter-fields'],
    queryFn: jobsApi.filterFields,
    staleTime: Infinity,
  })
}

/** Failed runs grouped by what went wrong, for the runs a filter covers. */
export function useFailureGroups(
  filter: FilterTreeWire | null,
  enabled = true,
) {
  return useQuery({
    queryKey: ['jobs', 'failure-groups', filter],
    queryFn: () => jobsApi.failureGroups(filter),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  })
}

/** Whether automation is paused, and how many runs wait or run. Runs in the
 * app shell, so it backs off when nothing is going on. */
export function useAutomation() {
  return useQuery({
    queryKey: ['automation'],
    queryFn: automationApi.status,
    refetchInterval: (query) => {
      const s = query.state.data
      // While runs are going: often, so the tracker follows them closely.
      return livePoll(
        s && (s.paused || s.pending + s.running > 0) ? 1500 : 15_000,
      )
    },
  })
}

export const useStopAutomation = () =>
  useAction(automationApi.stop, { stale: RUNS })
export const useResumeAutomation = () =>
  useAction(automationApi.resume, { stale: RUNS })

/** How many of the latest runs are read for each workflow's last one. */
const LATEST = 200

/** The newest run of each workflow, by name, among the latest runs. `all`:
 * these are every run there is, so a workflow not among them has never run. */
export function useLastRuns(): {
  last: Map<string, WorkflowJob>
  all: boolean
} {
  const { data } = useQuery({
    queryKey: ['jobs', 'latest'],
    queryFn: () => jobsApi.list(undefined, undefined, 0, LATEST),
    refetchInterval: 10000,
  })
  const last = new Map<string, WorkflowJob>()
  for (const job of data ?? []) {
    const seen = last.get(job.workflow_name)
    if (!seen || job.created_at > seen.created_at)
      last.set(job.workflow_name, job)
  }
  return { last, all: data !== undefined && data.length < LATEST }
}

/** "Run this step": a Try narrowed to one step on a record (the one changed
 * last unless one is named; the earlier steps' outputs are those of the last Try), asked only when
 * `mutate` is called. */
export function useStepTrial(onHost: boolean) {
  return useMutation({
    mutationFn: ({
      content,
      scripts,
      step,
      recordIds = [],
      files = {},
      inputs,
      values = {},
      madeUp,
      onLive,
      onStage,
    }: {
      /** The values it is started with, by name. */
      values?: Record<string, unknown>
      /** Where the host runs it: the files it is started with, stored. */
      inputs?: Record<string, FileRef[]>
      /** Test on this made-up record instead of `recordIds`. */
      madeUp?: MadeUpRecord
      /** The files it is started with, by input name. */
      files?: Record<string, File[]>
      content: string
      scripts: Record<string, string>
      /** Run up to this step only; none: every step. */
      step?: string
      /** The record to run it on; none: the one changed last. */
      recordIds?: string[]
      /** Told how far it has got, step by step, while it runs. */
      onLive?: (live: TrialLive) => void
      /** Where the host's test waits before it starts. */
      onStage?: (stage: TrialStage | null) => void
    }) => {
      if (onHost)
        return workflowsApi.tryOnHost(
          content,
          recordIds,
          1,
          scripts,
          undefined,
          undefined,
          step,
          madeUp,
          inputs,
          values,
          onLive ? (live) => live && onLive(live) : undefined,
          onStage,
        )
      const watch = onLive ? watchWord() : undefined
      let over = false
      if (onLive && watch)
        void (async () => {
          while (!over) {
            await new Promise((r) => setTimeout(r, LIVE_POLL_MS))
            if (over) break
            try {
              const live = await workflowsApi.watchTry(watch)
              if (!over && live.steps.length > 0) onLive(live)
            } catch {
              // Following it is a convenience; the answer still comes.
            }
          }
        })()
      return workflowsApi
        .tryMany(
          content,
          recordIds,
          files,
          1,
          scripts,
          step,
          madeUp,
          values,
          watch,
        )
        .finally(() => {
          over = true
        })
    },
  })
}

/** How often a test run here is asked how far it has got. */
const LIVE_POLL_MS = 750

/** A short random word naming one test, so the page can follow it. */
function watchWord(): string {
  return (
    Math.random().toString(36).slice(2, 10) + Date.now().toString(36)
  ).replace(/[^a-z0-9]/g, '')
}
