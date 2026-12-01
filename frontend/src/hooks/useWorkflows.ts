import {
  keepPreviousData,
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import {
  automationApi,
  jobsApi,
  workflowsApi,
  type AutomationStatus,
  type MadeUpRecord,
  type FolderChoice,
  type RunPick,
  type RunQuery,
  type TrialLive,
  type WorkflowJob,
} from '../api/workflows'
import { useToast } from '../components/ui/ToastProvider'
import type { FilterTreeWire } from '../utils/filterTree'
import { recordsApi, type RecordSelection } from '../api/records'
import type { FileRef } from '../api/files'
import { useDebouncedValue } from './useDebouncedValue'

/** After anything that queues, finishes or stops runs: the lists, and the status
 * bar's tracker at once, instead of whenever it next polls (idle, that is every
 * 15 seconds, long enough for a bulk start to go unseen). */
function refreshRuns(qc: QueryClient) {
  qc.invalidateQueries({ queryKey: ['jobs'] })
  qc.invalidateQueries({ queryKey: ['hosted-runs'] })
  qc.invalidateQueries({ queryKey: ['automation'] })
}

export function useWorkflows() {
  return useQuery({ queryKey: ['workflows'], queryFn: workflowsApi.list })
}

export function useWorkflow(stem: string) {
  return useQuery({
    queryKey: ['workflows', stem],
    queryFn: () => workflowsApi.get(stem),
    enabled: !!stem,
  })
}

export function useSaveWorkflow() {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: ({
      stem,
      content,
      baseVersion,
    }: {
      stem: string
      content: string
      baseVersion?: number | null
    }) => workflowsApi.save(stem, content, baseVersion),
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ['workflows'] })
      toast.success(`Workflow "${saved.name}" saved`)
    },
  })
}

export function useSetWorkflowEnabled() {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: ({ stem, enabled }: { stem: string; enabled: boolean }) =>
      workflowsApi.setEnabled(stem, enabled),
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ['workflows'] })
      toast.success(
        saved.enabled
          ? `“${saved.name}” is on: it starts by itself.`
          : `“${saved.name}” is off: it runs only when started by hand.`,
      )
    },
  })
}

/** What the workflow on screen would do, tried on records and undone; asked
 * again whenever the YAML, the records or the files change, or `run` does
 * (pressing Try again). */
export function useWorkflowPreview(
  content: string,
  recordIds: string[],
  files: Record<string, File[]>,
  enabled: boolean,
  scripts: Record<string, string> = {},
  onHost = false,
  run = 0,
) {
  const fileKey = Object.entries(files).map(([k, list]) => [
    k,
    list.map((f) => `${f.name}:${f.size}:${f.lastModified}`),
  ])
  return useQuery({
    queryKey: [
      'workflow-preview',
      content,
      recordIds,
      fileKey,
      scripts,
      onHost,
      run,
    ],
    // Where a host runs the workflows the trial runs there and is polled; a
    // newer ask (or leaving) stops the wait and the host's trial.
    queryFn: ({ signal }) =>
      onHost
        ? workflowsApi.tryOnHost(content, recordIds, undefined, scripts, signal)
        : workflowsApi.tryMany(content, recordIds, files, undefined, scripts),
    enabled,
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  })
}

export function useDeleteWorkflow() {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: ({ stem, force }: { stem: string; force?: boolean }) =>
      workflowsApi.delete(stem, force),
    onSuccess: (_data, { stem }) => {
      qc.invalidateQueries({ queryKey: ['workflows'] })
      toast.success(`Workflow "${stem}" deleted`)
    },
  })
}

export function useRunWorkflow() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      name,
      recordId,
      values,
      inputs,
    }: {
      name: string
      recordId: string
      values?: Record<string, unknown>
      inputs?: Record<string, FileRef[]>
    }) => workflowsApi.run(name, recordId, values, inputs),
    onSuccess: () => refreshRuns(qc),
  })
}

/** Run one workflow on several records at once. */
export function useRunWorkflowOnMany() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      name,
      selection,
      values,
    }: {
      name: string
      selection: RecordSelection
      values?: Record<string, unknown>
    }) => workflowsApi.runMany(name, selection, values),
    onSuccess: () => refreshRuns(qc),
  })
}

export function useRunWorkflowWithFiles() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      name,
      recordId,
      fileInputs,
      folders,
      values,
    }: {
      name: string
      recordId: string
      fileInputs: Record<string, File[]>
      folders?: Record<string, FolderChoice>
      values?: Record<string, unknown>
    }) =>
      workflowsApi.runWithFiles(name, recordId, fileInputs, folders, values),
    onSuccess: () => refreshRuns(qc),
  })
}

export function useJobs(status?: string, recordId?: string) {
  return useQuery({
    queryKey: ['jobs', status, recordId],
    queryFn: () => jobsApi.list(status, recordId),
    refetchInterval: (query) => {
      const jobs = query.state.data as WorkflowJob[] | undefined
      // Fast poll while jobs are active; slow baseline so newly-triggered
      // jobs (e.g. from record create/update hooks) appear without a manual refresh.
      return jobs?.some((j) => j.status === 'pending' || j.status === 'running')
        ? 2000
        : 5000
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
      return data?.some((j) => j.status === 'pending' || j.status === 'running')
        ? 2000
        : 5000
    },
  })
  const total = useQuery({
    queryKey: ['jobs', 'count', status, recordId, query],
    queryFn: () => jobsApi.count(status, recordId, undefined, query),
    placeholderData: keepPreviousData,
    refetchInterval: 5000,
  })
  return {
    jobs,
    total: total.data?.total ?? 0,
    isLoading: jobs.isLoading || total.isLoading,
    isFetching: jobs.isFetching || total.isFetching,
    error: jobs.error,
  }
}

export function useJobsAffectingRecord(recordId: string) {
  return useQuery({
    queryKey: ['jobs', 'affecting', recordId],
    queryFn: () => jobsApi.list(undefined, undefined, 0, 10, recordId),
    enabled: !!recordId,
  })
}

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
      return counts && counts.running + counts.pending > 0 ? 3000 : 15_000
    },
  })
}

export function useRerunJob() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => jobsApi.rerun(id),
    onSuccess: () => refreshRuns(qc),
  })
}

export function useDrainJobs() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: jobsApi.drain,
    onSuccess: () => refreshRuns(qc),
  })
}

export function useJob(id: string) {
  return useQuery({
    queryKey: ['job', id],
    queryFn: () => jobsApi.get(id),
    enabled: !!id,
    refetchInterval: (query) => {
      const job = query.state.data as WorkflowJob | undefined
      return job && (job.status === 'pending' || job.status === 'running')
        ? 2000
        : false
    },
  })
}

/** Repeat several runs at once (one request). */
export function useRerunJobs() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (which: RunPick) => jobsApi.rerunMany(which),
    onSuccess: () => refreshRuns(qc),
  })
}

/** Delete runs (one request): a waiting one never starts, a running one stops
 * before its next step. */
export function useDeleteJobs() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (which: RunPick) => jobsApi.deleteMany(which),
    onSuccess: () => {
      refreshRuns(qc)
      qc.invalidateQueries({ queryKey: ['job'] })
      qc.invalidateQueries({ queryKey: ['automation'] })
    },
  })
}

export function useCancelJob() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => jobsApi.cancel(id),
    onSuccess: () => {
      refreshRuns(qc)
      qc.invalidateQueries({ queryKey: ['job'] })
      qc.invalidateQueries({ queryKey: ['automation'] })
    },
  })
}

/** Whether automation is paused, and how many runs wait or run. Runs in the
 * app shell, so it backs off when nothing is going on. */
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

export function useAutomation() {
  return useQuery({
    queryKey: ['automation'],
    queryFn: automationApi.status,
    refetchInterval: (query) => {
      const s = query.state.data
      // While runs are going: often, so the tracker follows them closely.
      return s && (s.paused || s.pending + s.running > 0) ? 1500 : 15_000
    },
  })
}

function useAutomationAction(fn: () => Promise<AutomationStatus>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['automation'] })
      refreshRuns(qc)
      qc.invalidateQueries({ queryKey: ['job'] })
    },
  })
}

export const useStopAutomation = () => useAutomationAction(automationApi.stop)
export const useResumeAutomation = () =>
  useAutomationAction(automationApi.resume)

/** The newest run of each workflow, by name, among the latest runs. */
export function useLastRuns(): Map<string, WorkflowJob> {
  const { data } = useQuery({
    queryKey: ['jobs', 'latest'],
    queryFn: () => jobsApi.list(undefined, undefined, 0, 200),
    refetchInterval: 10000,
  })
  const last = new Map<string, WorkflowJob>()
  for (const job of data ?? []) {
    const seen = last.get(job.workflow_name)
    if (!seen || job.created_at > seen.created_at)
      last.set(job.workflow_name, job)
  }
  return last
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

/** How many records of a kind there are now (those matching `where`, a filter
 * tree, when given): a count, never a Try; asked again as it changes. */
export function useMatchingCount(schema: string, where: FilterTreeWire | null) {
  const asked = useDebouncedValue(JSON.stringify(where), 400)
  return useQuery({
    queryKey: ['workflow-matching', schema, asked],
    queryFn: async () =>
      (
        await recordsApi.counts('', {
          schema,
          filter: asked ? (JSON.parse(asked) as FilterTreeWire | null) : null,
        })
      )[schema] ?? 0,
    enabled: !!schema,
    staleTime: 15_000,
  })
}
