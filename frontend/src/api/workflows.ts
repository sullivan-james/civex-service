import { ApiError, api } from './client'
import type { FilterTreeWire } from '../utils/filterTree'
import type { BatchRevert } from './audit'
import type { SaveStage } from './saveStage'
import type { DataRule } from '../utils/workflowModel'
import { queryBody, type FileUpload, type RecordSelection } from './records'
import { apiUrl, hostFetch } from '../utils/host'
import { livePoll, onRunChanged } from '../hooks/useLiveUpdates'
import { fileBatches, filesApi, type FileRef } from './files'

export interface WorkflowInput {
  type: string
  label: string | null
  description: string | null
  /** For a value: what it is when none is given. */
  default?: unknown
}

export interface Workflow {
  name: string
  description: string | null
  steps: number
  filename: string
  stem: string
  record_schema: string | null
  inputs: Record<string, WorkflowInput> | null
  /** What starts it by itself, one line each; empty if only run by hand. */
  runs_on: string[]
  /** Off: its triggers start nothing; it runs only when someone starts it. */
  enabled: boolean
  /** Why the host no longer starts it by itself ("Stopped after 5 failures");
   * null or absent while it starts as usual. */
  stopped?: string | null
  /** Set when civex can't read it (an older format, a mistake in it): the first
   * problem. It is listed and opens as text to be fixed, but never runs. */
  cant_read?: string | null
}

export interface WorkflowTrigger {
  /** Null for a trigger about no kind of record (`workflow_finished`). */
  schema_name: string | null
  fields: string[] | null
  /** `workflow_finished`: the workflow whose end starts it. */
  workflow?: string | null
  /** `workflow_finished`: `succeeded` or `finished` (either way). */
  when?: string | null
}

/** A folder on the computer civex runs on, to read the files of a step from. */
export interface FolderChoice {
  folder: string
  glob?: string
  subfolders?: boolean
}

export interface WorkflowStep {
  id: string
  plugin: string
  config: Record<string, unknown>
  inputs: Record<string, string>
  condition: string | null
}

export interface WorkflowDetail extends Workflow {
  content: string
  step_list: WorkflowStep[]
  triggers: Record<string, WorkflowTrigger> | null
  /** On a host: the library version this is, sent back as `base_version`. */
  version?: number | null
  /** A newer version that waits to be used (published from a computer). */
  newest_version?: number | null
  /** Where it can run. */
  places?: string[]
}

export interface StepExecution {
  step_id: string
  plugin: string
  status: 'success' | 'failed' | 'skipped'
  inputs: Record<string, unknown>
  outputs: Record<string, unknown> | null
  duration_seconds: number
  error: string | null
  depends_on: string[]
}

export interface AffectedRecord {
  record_id: string
  schema_name: string
  /** Only on runs made before names stopped being stored (names are worked out
   * when looked at: `POST /records/labels`). */
  natural_name?: string | null
  action: 'created' | 'updated'
}

export interface ErrorDetails {
  kind: string
  message: string
  retryable: boolean
  step: string | null
}

/** One field that changed to start a run. */
export interface TriggerChange {
  field: string
  /** Short forms: a file shows its name, a list its length; null for nothing. */
  before: string | null
  after: string | null
  /** Whether the workflow's trigger was watching this field. */
  watched: boolean
}

/** What started a run, beyond the event name. */
export interface TriggerDetail {
  changes: TriggerChange[]
  /** The run whose own save started this one, when there is one. */
  caused_by: { job_id: string; workflow: string | null } | null
}

/** Something a step flagged: `civex warn` (the step went on) or `civex fail`
 * (it stopped). */
export interface RunNote {
  level: 'warn' | 'fail'
  step: string
  message: string
  /** The record it is about, when the step named one. */
  record: string | null
}

/** A note with the run it came from, as listed for one record. */
export interface RecordRunWarning extends RunNote {
  job_id: string
  workflow_name: string
  status: string
  finished_at: string | null
}

export interface WorkflowJob {
  id: string
  workflow_name: string
  record_id: string
  schema_name: string
  trigger: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled'
  error: string | null
  error_details: ErrorDetails | null
  log: string | null
  step_executions: StepExecution[] | null
  affected_records: AffectedRecord[] | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  /** 0 for a run started by a person or an edit; 1 for one started by another
   * run's save; and so on. */
  depth: number
  /** Null for a run started by hand, or one from before this was recorded. */
  trigger_detail: TriggerDetail | null
  /** `status`, but a completed run that left warnings is
   * `completed_with_warnings`. */
  outcome?: string
  /** How many warnings (not failures) the run's steps left. */
  warning_count?: number
  /** What the steps flagged, in order. */
  warnings?: RunNote[]
  /** Changes the workflow may not make, left out. */
  not_allowed_count?: number
}

export interface WorkflowTemplate {
  id: string
  title: string
  description: string
  workflow: string
  script: string | null
}

/** One version of a workflow kept on a host. */
export interface WorkflowVersionRow {
  version: number
  by: string | null
  at: string
  runs: number
}

/** A change of what runs: a version used, or switched on or off. */
export interface WorkflowChange {
  kind: 'version' | 'on' | 'off'
  from_version: number | null
  to_version: number | null
  by: string | null
  at: string
}

export interface WorkflowHistory {
  /** The version that runs. */
  running: number | null
  newest: number | null
  enabled: boolean
  versions: WorkflowVersionRow[]
  changes: WorkflowChange[]
}

export interface WorkflowVersionFile {
  path: string
  version: number
  /** Null for a file that is not text. */
  text: string | null
  sha256: string
  size: number
}

export interface WorkflowVersion {
  version: number
  content: string
  files: WorkflowVersionFile[]
}

export interface WorkflowRule {
  key: string
  label: string
  /** What choosing nothing means. */
  help: string
  chosen: string[]
}

export interface WorkflowRules {
  rules: WorkflowRule[]
  choices: { id: string; name: string; count: number | null }[]
  manage_url: string | null
  can_edit: boolean
}

/** A secret the host keeps for this project's workflows (never its value). */
export interface WorkflowSecret {
  name: string
  updated_at: string | null
}

export const workflowsApi = {
  /** The secrets that have a value; 501 where no host keeps them. */
  secrets: () =>
    api
      .get<{ secrets: WorkflowSecret[] }>('/workflows/secrets')
      .then((r) => r.secrets),
  setSecret: (name: string, value: string) =>
    api.put<void>(`/workflows/secrets/${encodeURIComponent(name)}`, { value }),
  deleteSecret: (name: string) =>
    api.delete<void>(`/workflows/secrets/${encodeURIComponent(name)}`),
  /** The host's rules for it (who may run it, whose runs wait for approval). */
  rules: (stem: string) =>
    api.get<WorkflowRules>(`/workflows/${encodeURIComponent(stem)}/rules`),
  setRules: (stem: string, chosen: Record<string, string[]>) =>
    api.put<WorkflowRules>(`/workflows/${encodeURIComponent(stem)}/rules`, {
      chosen,
    }),
  /** Its versions and every change of which one runs. */
  history: (stem: string) =>
    api.get<WorkflowHistory>(`/workflows/${encodeURIComponent(stem)}/history`),
  version: (stem: string, version: number) =>
    api.get<WorkflowVersion>(
      `/workflows/${encodeURIComponent(stem)}/versions/${version}`,
    ),
  /** Make `version` the one that runs. */
  use: (stem: string, version: number) =>
    api.post<WorkflowDetail>(`/workflows/${encodeURIComponent(stem)}/use`, {
      version,
    }),
  templates: () => api.get<WorkflowTemplate[]>('/workflows/templates'),
  /** Source typing a record of `schema`, for completion in step code. */
  types: (schema: string, language: 'python' | 'typescript' = 'python') =>
    api.get<{ language: string; source: string }>(
      `/workflows/types/${encodeURIComponent(schema)}?language=${language}`,
    ),
  list: () => api.get<Workflow[]>('/workflows'),
  /** Let a workflow the host stopped (after repeated failures) start again. */
  startAgain: (stem: string) =>
    api.post<void>(`/workflows/${encodeURIComponent(stem)}/start-again`, {}),
  get: (stem: string) =>
    api.get<WorkflowDetail>(`/workflows/${encodeURIComponent(stem)}`),
  save: (stem: string, content: string, baseVersion?: number | null) =>
    api.put<WorkflowDetail>(`/workflows/${encodeURIComponent(stem)}`, {
      content,
      base_version: baseVersion ?? null,
    }),
  delete: (stem: string, force = false) =>
    api.delete<void>(
      `/workflows/${encodeURIComponent(stem)}${force ? '?force=true' : ''}`,
    ),
  /** One run of a workflow per record (or per batch), in one request: for
   * the ticked records, or every record a list's query shows. */
  /** `values`: what it asks for when started, by name (left out: defaults). */
  runMany: (
    name: string,
    selection: RecordSelection,
    values?: Record<string, unknown>,
  ) =>
    api.post<RerunResult>(`/workflows/${encodeURIComponent(name)}/run-many`, {
      ...('ids' in selection
        ? { record_ids: selection.ids }
        : queryBody(selection.query, selection.collection)),
      ...(values && Object.keys(values).length > 0 ? { values } : {}),
    }),
  run: (
    name: string,
    record_id: string,
    values?: Record<string, unknown>,
    /** Files it is started with, already stored, by input name: how a host
     * takes them (`storeForTest`). */
    inputs?: Record<string, FileRef[]>,
  ) =>
    api.post<WorkflowJob | HostedRun>(
      `/workflows/${encodeURIComponent(name)}/run`,
      {
        record_id,
        ...(values && Object.keys(values).length > 0 ? { values } : {}),
        ...(inputs && Object.keys(inputs).length > 0 ? { inputs } : {}),
      },
    ),

  setEnabled: (stem: string, enabled: boolean) =>
    api.patch<WorkflowDetail>(`/workflows/${encodeURIComponent(stem)}`, {
      enabled,
    }),
  /** Try it on these records, or with none named on the `sample` records
   * of its kind changed most recently; nothing is kept. */
  tryMany: (
    content: string,
    recordIds: string[],
    fileInputs: Record<string, File[]> = {},
    sample = 5,
    scripts: Record<string, string> = {},
    onlyStep?: string,
    madeUp?: MadeUpRecord,
    /** The values it is started with, by name. */
    values: Record<string, unknown> = {},
    /** A word naming this test, to follow its steps (`watchTry`). */
    watch?: string,
  ) => {
    const files = Object.entries(fileInputs).filter(([, f]) => f.length > 0)
    const madeUpFiles = madeUp?.files ?? []
    const madeUpBody = madeUp ? madeUpWire(madeUp) : undefined
    if (files.length === 0 && madeUpFiles.length === 0)
      return api.post<TrialMany>('/workflows/try-many', {
        content,
        record_ids: recordIds,
        sample,
        ...(Object.keys(scripts).length > 0 ? { scripts } : {}),
        ...(onlyStep ? { only_step: onlyStep } : {}),
        ...(madeUpBody ? { made_up: madeUpBody } : {}),
        ...(Object.keys(values).length > 0 ? { values } : {}),
        ...(watch ? { watch } : {}),
      })
    const form = new FormData()
    form.append('content', content)
    form.append('scripts', JSON.stringify(scripts))
    form.append('sample', String(sample))
    if (onlyStep) form.append('only_step', onlyStep)
    if (madeUpBody) form.append('made_up', JSON.stringify(madeUpBody))
    if (Object.keys(values).length > 0)
      form.append('values', JSON.stringify(values))
    if (watch) form.append('watch', watch)
    for (const id of recordIds) form.append('record_ids', id)
    for (const [name, list] of files) for (const f of list) form.append(name, f)
    for (const { field, file } of madeUpFiles)
      form.append(`made_up.${field}`, file, file.name)
    return api.upload<TrialMany>('/workflows/try-many', form)
  },

  /** How far the test started with `watch` has got, step by step; empty
   * when it isn't running (yet, or any more). */
  watchTry: (watch: string) =>
    api.get<TrialLive>(
      `/workflows/try-many/${encodeURIComponent(watch)}/steps`,
    ),

  /** Try it where the host runs workflows: ask the host for a trial (it runs on
   * the host's runner, nothing is applied or kept), then poll it until it has
   * finished. Each request is short; `signal` stops the wait and tells the host
   * nobody is waiting any more. */
  tryOnHost: async (
    content: string,
    recordIds: string[],
    sample = 5,
    scripts: Record<string, string> = {},
    signal?: AbortSignal,
    pollMs = TRIAL_POLL_MS,
    onlyStep?: string,
    madeUp?: MadeUpRecord,
    /** Files it is started with, by input name, already stored
     * (`storeForTest`). */
    inputs: Record<string, FileRef[]> = {},
    values: Record<string, unknown> = {},
    /** Told how far it has got each time it is asked, null once over. */
    onLive?: (live: TrialLive | null) => void,
    /** Told where it waits before it starts (`HostedTrial.stage`). */
    onStage?: (stage: TrialStage | null) => void,
  ): Promise<TrialMany> => {
    const started = await api.post<HostedTrial>('/workflows/trials', {
      content,
      record_ids: recordIds,
      sample,
      ...(Object.keys(scripts).length > 0 ? { scripts } : {}),
      ...(onlyStep ? { only_step: onlyStep } : {}),
      ...(madeUp ? { made_up: madeUpWire(madeUp) } : {}),
      ...(Object.keys(inputs).length > 0 ? { inputs } : {}),
      ...(Object.keys(values).length > 0 ? { values } : {}),
    })
    const done = (t: HostedTrial) => TRIAL_FINISHED.includes(t.status)
    onStage?.(started.stage ?? null)
    if (!started.id || done(started))
      return { trials: started.trials, sampled: started.sampled }
    const id = encodeURIComponent(started.id)
    for (;;) {
      if (signal?.aborted) {
        api.delete<void>(`/workflows/trials/${id}`).catch(() => undefined)
        throw new DOMException('Cancelled', 'AbortError')
      }
      const now = await api.get<HostedTrial>(`/workflows/trials/${id}`)
      onLive?.(done(now) ? null : (now.live ?? null))
      onStage?.(done(now) ? null : (now.stage ?? null))
      if (done(now)) {
        if (now.error) throw new Error(now.error)
        return {
          trials: [...started.trials, ...now.trials],
          sampled: started.sampled,
        }
      }
      // Asked again when the server says it changed, else every so often.
      await new Promise<void>((resolve) => {
        const stop = onRunChanged((changed) => {
          if (changed === started.id) finish()
        })
        const timer = setTimeout(finish, livePoll(pollMs, 5_000))
        function finish() {
          clearTimeout(timer)
          stop()
          resolve()
        }
      })
    }
  },

  /** A step script (`run.script`) under `_civex/`; `content` is null when
   * there is no such file yet. */
  getScript: (path: string) =>
    api.get<{ path: string; content: string | null }>(
      `/workflows/scripts/${path.split('/').map(encodeURIComponent).join('/')}`,
    ),
  /** The files of a workflow's own folder (`steps/<stem>/`), which each of
   * its steps runs beside; paths as `getScript` takes them. */
  files: (stem: string) =>
    api.get<{
      folder: string
      files: string[]
      /** Files that are not editable text (a JAR, a model). */
      binaries: { path: string; size: number; version: number | null }[]
    }>(`/workflows/${encodeURIComponent(stem)}/files`),
  /** Save a file of a workflow's folder from the file itself (streamed): text or
   * not is decided by what it holds. Over a limit the answer says it in MB. */
  uploadFile: async (path: string, file: Blob) => {
    const res = await hostFetch(
      apiUrl(
        `/workflows/files/${path.split('/').map(encodeURIComponent).join('/')}`,
      ),
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: file,
      },
    )
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new ApiError(body.detail, res.status, body)
    return body as {
      path: string
      binary: boolean
      size: number
      version: number | null
    }
  },
  /** The bytes of a file of the workflow's folder, to save. */
  downloadFile: async (path: string) => {
    const res = await hostFetch(
      apiUrl(
        `/workflows/files/${path.split('/').map(encodeURIComponent).join('/')}`,
      ),
    )
    if (!res.ok) throw new ApiError('Could not download the file', res.status)
    return res.blob()
  },
  saveScript: (path: string, content: string) =>
    api.put<{ path: string; content: string }>(
      `/workflows/scripts/${path.split('/').map(encodeURIComponent).join('/')}`,
      { content },
    ),

  /** Which record each example file name would be attached to by Save as
   * records (files), with the step's own matching; nothing is changed. */
  previewFiles: (body: {
    names: string[]
    schema: string
    match_on: string
    pattern: string
    workflow_schema: string
  }) =>
    api.post<
      {
        name: string
        key: string | null
        record_id: string | null
        record_name: string | null
      }[]
    >('/workflows/preview-files', body),
  /** Everything step `step` (from 0) could refer to, by where it comes from,
   * with the last Try's previews: the one chooser's list. */
  sources: (body: {
    content: string
    step: number
    want?: string | null
    record_id?: string | null
    scripts?: Record<string, string>
    values?: Record<string, unknown>
  }) => api.post<SourceGroup[]>('/workflows/sources', body),
  /** The columns of the table a step gets from the last Try, three values each. */
  inputColumns: (body: {
    content: string
    step: number
    input?: string
    record_id?: string | null
    scripts?: Record<string, string>
  }) =>
    api.post<{
      source: string | null
      rows: number | null
      columns: { heading: string; values: string[] }[] | null
    }>('/workflows/input-columns', body),
  /** Remove a file of a workflow's own folder. */
  deleteScript: (path: string) =>
    api.delete<void>(
      `/workflows/scripts/${path.split('/').map(encodeURIComponent).join('/')}`,
    ),

  runWithFiles: async (
    name: string,
    recordId: string,
    fileInputs: Record<string, File[]>,
    folders: Record<string, FolderChoice> = {},
    values: Record<string, unknown> = {},
  ): Promise<WorkflowJob> => {
    const form = new FormData()
    form.append('record_id', recordId)
    if (Object.keys(values).length > 0)
      form.append('values', JSON.stringify(values))
    // A folder on this computer is read by the server itself: only its path
    // is sent, nothing is uploaded.
    if (Object.keys(folders).length > 0)
      form.append('folders', JSON.stringify(folders))
    for (const [inputName, files] of Object.entries(fileInputs)) {
      for (const file of files) {
        form.append(inputName, file)
      }
    }
    const res = await hostFetch(
      apiUrl(`/workflows/${encodeURIComponent(name)}/run`),
      {
        method: 'POST',
        body: form,
      },
    )
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      throw new ApiError(body.detail, res.status, body)
    }
    return res.json()
  },
}

/** How often a hosted trial is asked after, and when it is over. */
export const TRIAL_POLL_MS = 1000
const TRIAL_FINISHED = ['completed', 'failed', 'cancelled']

/** A trial the host runs on its runner (`POST /workflows/trials`). */
export interface HostedTrial {
  id: string
  workflow: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled'
  /** Why the trial as a whole failed (took too long, no runner free). */
  error: string | null
  trials: TrialOnRecord[]
  sampled: boolean
  /** Where it stands before it has ended, when the host says: not picked
   * up yet, waiting for a runner, getting ready, running. */
  stage?: TrialStage | null
  /** While it runs: how far the record being tried has got. */
  live?: TrialLive | null
}

export type TrialStage =
  | 'queued'
  | 'gathering'
  | 'waiting_for_runner'
  | 'no_runner'
  | 'preparing'
  | 'running'

/** Where a step of a test is: not started, handed to a runner that hasn't
 * taken it, getting ready, running, or over. */
export type LiveState =
  'waiting' | 'queued' | 'preparing' | 'running' | 'done' | 'failed' | 'skipped'

/** One step of a test while it runs: `seconds` so far (or taken, once
 * over), and the last lines it printed. */
export interface LiveStep {
  id: string
  state: LiveState
  seconds: number | null
  log: string[]
}

/** A running test's steps, for the record being tried now. */
export interface TrialLive {
  record_id: string | null
  steps: LiveStep[]
}

/** One value a trial run would change. */
export interface TrialFieldChange {
  field: string
  label: string
  dtype: string | null
  before: unknown
  after: unknown
  /** A long value was cut short. */
  clipped?: boolean
}

/** A small file a trial would store, shown inline: its first bytes, or a
 * small raster image. */
export interface TrialFilePreview {
  kind: 'text' | 'image'
  text?: string | null
  data_url?: string | null
}

/** One record a trial run would create, change or delete. */
export interface TrialRecordChange {
  record_id: string
  schema_name: string | null
  name: string | null
  action: 'created' | 'updated' | 'deleted'
  fields: TrialFieldChange[]
  /** Changed values left out: only the first are listed. */
  more_fields?: number
  /** Previews of the small files it would store, by their sha256. */
  previews?: Record<string, TrialFilePreview>
}

/** What trying a workflow on a record would have done; nothing was kept. */
/** A trial on one record of several. */
export interface TrialOnRecord {
  record_id: string
  name: string | null
  /** Null when it can't run there; `problem` says why. */
  result: TrialResult | null
  problem: string | null
  /** The record was made up for the test and never kept. */
  made_up?: boolean
}

/** A record made up to test on: created inside the test and never kept. Its
 * `id` stays the same while it is edited, so steps already tested on it can
 * be reused. */
export interface MadeUpRecord {
  id: string
  collection: string
  schema_name: string
  data: Record<string, unknown>
  parent_record_id?: string
  /** Files chosen for its file fields, sent with the test. */
  files: FileUpload[]
}

const storedForTest = new WeakMap<File, FileRef>()

/** Stores files a test where the host runs it is given (a host takes them
 * stored, then named), each file once while the page is open: testing again
 * sends nothing new. Rejects with the reason one couldn't be stored. */
export async function storeForTest(files: File[]): Promise<FileRef[]> {
  const todo = files.filter((f) => !storedForTest.has(f))
  for (const batch of fileBatches(todo)) {
    const got = await filesApi.uploadBatch(batch)
    got.files.forEach((ref, i) => storedForTest.set(batch[i], ref))
    if (got.stopped) throw new Error(got.stopped.message)
  }
  return files.map((f) => storedForTest.get(f) as FileRef)
}

function madeUpWire(m: MadeUpRecord) {
  return {
    id: m.id,
    collection: m.collection,
    schema_name: m.schema_name,
    data: m.data,
    ...(m.parent_record_id ? { parent_record_id: m.parent_record_id } : {}),
  }
}

export interface TrialMany {
  trials: TrialOnRecord[]
  /** The records were picked by the server: the latest changed. */
  sampled: boolean
}

export interface TrialResult {
  ok: boolean
  steps: StepExecution[]
  changes: TrialRecordChange[]
  /** Records it touched beyond `changes` (only the first are listed). */
  more_changes?: number
  /** `changes` are what one step tried would leave, before a run saves. */
  unapplied?: boolean
  /** Runs its saves would start, by workflow name. */
  would_start: Record<string, number>
  /** What the workflow's `may_change` would leave out of a run. */
  not_allowed?: RunNotAllowed[]
  /** `may_change` entries that would allow all it changed. */
  wanted?: DataRule[]
  error: ErrorDetails | null
  log: string | null
  /** Files the steps need that are only on the server: the test didn't run
   * (it downloads nothing without being asked). */
  files_not_here?: FileNotHere[]
}

/** A file of the tested record that isn't on this computer. */
export interface FileNotHere {
  record_id: string
  sha256: string
  filename: string
  size?: number | null
}

/** The narrowing a run list can ask for beyond status and record. */
export interface RunQuery {
  /** Only runs of the workflow with exactly this name. */
  workflow?: string
  trigger?: string
  search?: string
  /** `column:asc|desc` */
  sort?: string
  /** The same filter tree the records explorer uses, over run fields. */
  filter?: FilterTreeWire | null
}

function setRunQuery(p: URLSearchParams, q?: RunQuery) {
  if (q?.workflow) p.set('workflow', q.workflow)
  if (q?.trigger) p.set('trigger', q.trigger)
  if (q?.search) p.set('search', q.search)
  if (q?.sort) p.set('sort', q.sort)
  if (q?.filter) p.set('filter', JSON.stringify(q.filter))
}

/** Which runs a bulk action covers: those ticked, or every run the list
 * shows for a filter and search (`every` when nothing narrows it). */
export type RunPick =
  | { ids: string[] }
  | { filter?: FilterTreeWire; search?: string; every?: boolean }

/** What deleting runs came to. */
export interface DeleteRunsResult {
  deleted: number
}

/** What repeating several runs came to: the new runs, and any that couldn't be
 * repeated, with why. */
export interface RerunResult {
  started: WorkflowJob[]
  skipped: { id: string; reason: string }[]
  /** Set instead of `started` where the host makes the runs itself. */
  hosted?: HostedRun | null
  /** Runs queued in all (`started` lists the first 500) and the records they
   * are for. */
  runs?: number
  records?: number
}

/** A run the host started in place of this machine (answered 202). */
export interface HostedRun {
  id: string
  workflow: string
  status: string
  /** Where the host shows the run. */
  url: string | null
  record_count: number
}

export const isHostedRun = (r: unknown): r is HostedRun =>
  typeof r === 'object' && r !== null && 'record_count' in r

/** A set of files a run kept with `civex artifact upload`. `url` is where the
 * host serves it as a zip; without one it is `/jobs/{id}/artifacts/{name}`. */
export interface RunArtifact {
  name: string
  size: number
  files?: number | null
  url?: string | null
}

/** One run in `GET /runs`: the host's own runs where it makes them. */
export interface RunRow {
  id: string
  workflow: string
  /** The workflow's version it ran, on a host. */
  workflow_version?: number | null
  status: string
  trigger: string
  batch_size: number
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration_seconds: number | null
  error: string | null
  log: string | null
  url: string | null
  /** Progress, when the host knows it. */
  step?: string | null
  done?: number | null
  total?: number | null
  steps_done?: number | null
  steps_total?: number | null
  artifacts?: RunArtifact[] | null
  /** What a host's run came to: `records` it ran on, `changed` it wrote. */
  counts?: Record<string, number>
  /** Where a run that has not ended stands: `queued`, `waiting_for_runner`,
   * `preparing` or `running`; null when the host cannot say. */
  stage?: string | null
  /** Since when it has stood there. */
  stage_since?: string | null
  /** The run whose end started this one, and the runs this one's end
   * started (or will: no `run_id` yet). */
  after?: RunChainLink | null
  then?: RunChainLink[]
  /** Whether the person asking started it; null when not known. */
  mine?: boolean | null
  /** Records it did not get done so far, when counted. */
  failed?: number | null
  chunks_done?: number | null
  chunks_total?: number | null
  /** Changes left out because the workflow may not make them. */
  not_allowed_count?: number
  /** A run waiting for review (`status` `review`): how many changes it
   * holds, until when, and whether the caller may approve or reject them. */
  held_count?: number | null
  held_until?: string | null
  can_review?: boolean
  /** A run waiting for approval to run (`status` `approval`): who caused it
   * and what it would get. Approve and reject are `can_review`'s. */
  approval?: RunApproval | null
  /** How long saving what the steps changed took. */
  saving_seconds?: number | null
  /** While it saves: how far (`done` of `total` records) and what it has
   * saved so far, per kind and field. */
  saving_progress?: SavingProgress | null
  /** While the host gets the first step ready: records read in so far. */
  preparing_done?: number | null
  preparing_total?: number | null
  /** It sets up an environment before its steps (a step runs a program). */
  has_setup?: boolean
  /** What the host lets this page do with the run. */
  can_cancel?: boolean
  can_rerun?: boolean
  /** Which of `only_failed` and `fresh` a rerun may ask for. */
  rerun_options?: string[]
  /** The records the run did not get done, and why (at most 100). */
  failed_records?: RunFailedRecord[] | null
  /** `status`, but a completed run that left warnings is
   * `completed_with_warnings`. */
  outcome?: string
  /** How many warnings (`civex warn`) the run's steps left. */
  warning_count?: number
  /** The warnings, in the single-run read, when the host keeps them (at most
   * 100). */
  warnings?: RunNote[] | null
  /** Each step and how it went, in the single-run read. */
  steps?:
    | {
        step_id: string
        /** Its name in the workflow, when it has one. */
        name?: string | null
        status: string
        /** When it started on the run's first record. */
        started_at?: string | null
        duration_seconds: number
        /** What the step printed, a line each. */
        log?: string[]
        /** What the host did for it (cache restored, ...). */
        notes?: string[]
        /** What its setup commands printed, apart from its own lines. */
        setup_log?: string[]
        /** What it ran in (image and digest, or this machine's tools). */
        environment?: Record<string, string>
        /** The kind of step. */
        plugin?: string
        /** Why it failed (one record's reason, for many). */
        error?: string | null
        /** On many records: how many it ended in each status. */
        records?: Record<string, number>
        longest_seconds?: number | null
        /** A host's runs: the wait for a runner and the getting ready,
         * apart from `duration_seconds`. */
        waited_seconds?: number | null
        prepared_seconds?: number | null
        /** This machine's runs: the steps it took its inputs from. */
        depends_on?: string[]
        /** Its inputs, with how many items or rows each was. */
        got?: { name: string; count: number | null }[]
        /** What it gave, long values cut. */
        outputs?: Record<string, unknown> | null
        /** A saving step's counts. */
        saved?: RunStepSaved | null
        /** Why a saving step left rows or files out, once per reason. */
        problems?: RunStepProblem[]
        /** A host's runs: each output it gave, on how many records. */
        gave?: { name: string; records: number; items: number }[]
        /** got/saved/problems/gave were read from the first records only. */
        stories_partial?: boolean
        /** How its environment was made, when the host can say. */
        built?: StepBuilt | null
      }[]
    | null
  /** The record a run on one record was for. */
  record_id?: string | null
  /** Who started it, when known. */
  started_by?: string | null
  /** Minutes on the host's runners, and their kind, when it says. */
  minutes?: number | null
  runner_class?: string | null
  /** Whether undo may be asked. */
  can_undo?: boolean
  /** Whether what it changed and what each step gave may be read. */
  may_see_details?: boolean
  /** The run this one was started again from. */
  rerun_of?: string | null
  /** How long the host keeps what each step took in and gave per record
   * (null: kept with the run), and whether it still has it. */
  flow_hours?: number | null
  flow_kept?: boolean
}

/** A run before or after another in a chain of workflows. */
export interface RunChainLink {
  workflow: string
  run_id: string | null
  status: string
}

/** How far a run's save has got. */
export interface SavingProgress {
  done: number
  total: number
  save?: SaveStage | null
}

/** How a step's environment was made; each part null when not known. */
export interface StepBuilt {
  image?: string | null
  digest?: string | null
  image_pulled?: boolean | null
  image_seconds?: number | null
  setup: {
    command: string
    seconds?: number | null
    exit_code?: number | null
    /** the host kept this line's result from an earlier run */
    reused?: boolean
    /** when a reused line was built, if the host knows */
    built_at?: string | null
  }[]
  setup_seconds?: number | null
  setup_reused_from?: string | null
  packages: string[]
  packages_more: number
  cache_restored?: boolean | null
  cache_saved?: boolean | null
  cache_detail?: string | null
  cpu?: number | null
  memory_mb?: number | null
  scratch_mb?: number | null
  peak_memory_mb?: number | null
  cpu_seconds?: number | null
  /** Scratch space in use at the end and at most (null: not measured). */
  scratch_used_mb?: number | null
  scratch_peak_mb?: number | null
  runner?: string | null
  sandbox?: string | null
  sandbox_reused?: boolean | null
  sandbox_seconds?: number | null
}

/** One record of a run (`GET /runs/{id}/records`). */
export interface RunRecordRow {
  job_id: string
  record_id: string | null
  name: string | null
  kind: string | null
  status: string
  /** None in a batch: only the batch's time is known. */
  seconds: number | null
  /** Run together with others: how many records its run held. */
  batch?: number | null
  error: string | null
  summary: string | null
  changes: {
    record_id: string
    action: string
    name: string | null
    kind: string | null
    fields: { field: string; label: string; before: unknown; after: unknown }[]
    field_names: string[]
    field_count: number
  }[]
  more_changes: number
}

export interface RunRecords {
  rows: RunRecordRow[]
  total: number
  statuses: Record<string, number>
  /** Records the run changed or that failed, the whole run. */
  changed: number
  offset: number
  limit: number
}

/** What a saving step of a run did with what it was given. */
export interface RunStepSaved {
  created: number
  updated: number
  unchanged: number
  not_saved: number
  /** Files passed over: not of a type the step takes. */
  not_for_step: number
  unit: 'row' | 'file' | string
}

/** One reason a saving step left rows or files out. */
export interface RunStepProblem {
  reason: string
  count: number
  examples: string[]
}

/** One step of a run, as the single-run read gives it. */
export type RunStepDetail = NonNullable<RunRow['steps']>[number]

/** What a run wrote (`GET /runs/{id}/changes`). */
export interface RunChanges {
  kinds: {
    kind: string | null
    added: number
    changed: number
    deleted: number
    restored: number
  }[]
  fields: { kind: string | null; field: string; label: string; count: number }[]
  fields_partial: boolean
  records: {
    record_id: string
    action: string
    name: string | null
    kind: string | null
    status: string | null
    fields: {
      field: string
      label: string
      before: unknown
      after: unknown
      deleted?: boolean
    }[]
    more_fields: number
  }[]
  more_records: number
  total: number
  /** Changes left out: the workflow may not make them (at most 200). */
  not_allowed?: RunNotAllowed[]
  not_allowed_count?: number
  /** A run waiting for review: the changes it holds (at most 50). */
  held?: RunHeldChange[]
  held_count?: number
}

/** A change a run left out: its workflow may not make it. */
export interface RunNotAllowed {
  record_id: string | null
  name: string | null
  kind: string | null
  collection: string | null
  op: string
  field: string | null
  reason: string
  step: string | null
}

/** A change a run waiting for review holds. */
export interface RunHeldChange {
  action: string
  record_id: string | null
  name: string | null
  kind: string | null
  collection: string | null
  fields: { name: string; before: unknown; after: unknown }[]
  more_fields: number
}

export interface RunFailedRecord {
  record_id: string
  error: string
}

/** How to run a run again. */
export interface RerunOptions {
  only_failed?: boolean
  fresh?: boolean
}

/** Download one artifact: fetched (so the host's sign-in goes with it) and
 * handed to the browser as `<name>.zip`. */
export async function downloadArtifact(
  a: RunArtifact,
  jobId: string,
): Promise<{ blob: Blob; filename: string }> {
  const target =
    a.url ??
    apiUrl(
      `/jobs/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(a.name)}`,
    )
  const res = await hostFetch(target)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new ApiError(body.detail ?? 'Download failed', res.status, body)
  }
  return { blob: await res.blob(), filename: `${a.name}.zip` }
}

export const runsApi = {
  get: (id: string) => api.get<RunRow>(`/runs/${encodeURIComponent(id)}`),
  cancel: (id: string) =>
    api.post<RunRow>(`/runs/${encodeURIComponent(id)}/cancel`, {}),
  rerun: (id: string, options: RerunOptions = {}) =>
    api.post<RunRow>(`/runs/${encodeURIComponent(id)}/rerun`, options),
  /** Save, or drop, what a run waiting for review holds. */
  approve: (id: string) =>
    api.post<RunRow>(`/runs/${encodeURIComponent(id)}/approve`, {}),
  reject: (id: string) =>
    api.post<RunRow>(`/runs/${encodeURIComponent(id)}/reject`, {}),
  list: (workflow?: string) =>
    api.get<RunRow[]>(
      `/runs${workflow ? `?workflow=${encodeURIComponent(workflow)}` : ''}`,
    ),
  changes: (id: string) =>
    api.get<RunChanges>(`/runs/${encodeURIComponent(id)}/changes`),
  /** A run's records, a page at a time. */
  records: (
    id: string,
    q: {
      offset?: number
      limit?: number
      status?: string
      sort?: string
      changed?: boolean
    } = {},
  ) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(q))
      if (v !== undefined && v !== '') p.set(k, String(v))
    return api.get<RunRecords>(
      `/runs/${encodeURIComponent(id)}/records${p.size ? `?${p}` : ''}`,
    )
  },
  /** One step's inputs and outputs (on many records: `record`'s, else a
   * failed one's, else the first). */
  step: (id: string, step: string, record?: string) =>
    api.get<
      StepExecution & {
        job_id: string
        record_id: string | null
        clipped: boolean
        /** Too big to keep: only the names of what it took in and gave. */
        names_only?: boolean
      }
    >(
      `/runs/${encodeURIComponent(id)}/steps/${encodeURIComponent(step)}${
        record ? `?record=${encodeURIComponent(record)}` : ''
      }`,
    ),
  planUndo: (id: string, force = false) =>
    api.get<BatchRevert>(`/runs/${encodeURIComponent(id)}/undo?force=${force}`),
  undo: (id: string, force = false) =>
    api.post<BatchRevert>(`/runs/${encodeURIComponent(id)}/undo`, { force }),
}

export const jobsApi = {
  /** What runs flagged about one record (`civex warn --record`), newest run
   * first: for showing beside the record. */
  warningsFor: (recordId: string, limit = 50) =>
    api.get<RecordRunWarning[]>(
      `/jobs/warnings?record_id=${encodeURIComponent(recordId)}&limit=${limit}`,
    ),
  list: (
    status?: string,
    recordId?: string,
    offset?: number,
    limit?: number,
    affectedRecordId?: string,
    query?: RunQuery,
  ) => {
    const p = new URLSearchParams()
    if (status) p.set('status', status)
    if (recordId) p.set('record_id', recordId)
    if (affectedRecordId) p.set('affected_record_id', affectedRecordId)
    setRunQuery(p, query)
    if (offset !== undefined) p.set('offset', String(offset))
    if (limit !== undefined) p.set('limit', String(limit))
    const qs = p.toString()
    return api.get<WorkflowJob[]>(`/jobs${qs ? `?${qs}` : ''}`)
  },
  count: (
    status?: string,
    recordId?: string,
    affectedRecordId?: string,
    query?: RunQuery,
  ) => {
    const p = new URLSearchParams()
    if (status) p.set('status', status)
    if (recordId) p.set('record_id', recordId)
    if (affectedRecordId) p.set('affected_record_id', affectedRecordId)
    setRunQuery(p, query)
    const qs = p.toString()
    return api.get<{ total: number }>(`/jobs/count${qs ? `?${qs}` : ''}`)
  },
  get: (id: string) => api.get<WorkflowJob>(`/jobs/${id}`),
  artifacts: (id: string) =>
    api.get<RunArtifact[]>(`/jobs/${encodeURIComponent(id)}/artifacts`),
  rerun: (id: string) => api.post<WorkflowJob>(`/jobs/${id}/rerun`, {}),
  cancel: (id: string) => api.post<WorkflowJob>(`/jobs/${id}/cancel`, {}),
  /** Repeat several runs in one request. */
  rerunMany: (which: RunPick) => api.post<RerunResult>('/jobs/rerun', which),
  /** Delete runs, whatever their state: a waiting one never starts. */
  deleteMany: (which: RunPick) =>
    api.post<DeleteRunsResult>('/jobs/delete', which),
  filterFields: () => api.get<RunFilterField[]>('/jobs/filter-fields'),
  failureGroups: (filter?: FilterTreeWire | null) =>
    api.get<FailureGroup[]>(
      `/jobs/failure-groups${filter ? `?filter=${encodeURIComponent(JSON.stringify(filter))}` : ''}`,
    ),
  drain: () => api.post<{ status: string }>('/jobs/drain', {}),
}

export interface AutomationStatus {
  /** While true nothing new starts: triggers fire nothing and manual runs are
   * refused. */
  paused: boolean
  pending: number
  running: number
  /** How many runs a stop just cancelled. */
  cancelled: number
  /** The current stretch of work, counted by the server; null when idle. */
  batch: AutomationBatch | null
  /** For each run going on in this server, the step it is on and how far
   * that step has got (as its plugin reports it). */
  steps: RunStep[]
}

export interface RunStep {
  job_id: string
  workflow: string
  step: string
  plugin: string
  /** How much of the step is done, as the plugin counts it; null until it says. */
  done: number | null
  /** How much there is in all; null if the plugin can't say. */
  total: number | null
  /** What the step is doing now, in the plugin's words. */
  message: string
}

export interface AutomationBatch {
  total: number
  active: number
  completed: number
  failed: number
  cancelled: number
  started_at: string
}

/** A field a run filter may test (`GET /jobs/filter-fields`). */
export interface RunFilterField {
  name: string
  label: string
  type: string
  description: string
  choices: string[] | null
  operators: string[]
}

/** Failed runs that failed the same way. */
export interface FailureGroup {
  workflow: string
  kind: string | null
  step: string | null
  message: string | null
  count: number
  last_at: string
}

export const automationApi = {
  status: () => api.get<AutomationStatus>('/automation'),
  stop: () => api.post<AutomationStatus>('/automation/stop', {}),
  resume: () => api.post<AutomationStatus>('/automation/resume', {}),
}

/** One thing a step could refer to (`workflows/sources`). */
export interface SourceEntry {
  ref: string
  name: string
  kind: 'table' | 'files' | 'value' | null
  preview: string | null
  /** What the step sees: `$CIVEX_IN/calls.csv`. */
  sees: string
  used_by: number
  available: boolean
  /** Why it can't be chosen here ("comes later", "needs a table"). */
  reason: string | null
}

/** What a step or run does to one kind of record. */
export interface KindChanges {
  kind: string | null
  created: number
  updated: number
  deleted: number
  restored?: number
  files: number
  /** The fields it sets, as shown. */
  fields: string[]
  rows: ChangeRow[]
}

export interface ChangeRow {
  record: string | null
  name: string | null
  op: 'create' | 'update' | 'delete' | 'restore' | string
  values: Record<string, { old: unknown; new: unknown }>
}

/** What a step did to records in the last Try (`updates` of its result). */
export interface RecordWrites {
  records: number
  fields: string[]
  created: number
  deleted: number
  files: number
  /** The same per kind of record, with rows for a table. */
  kinds?: KindChanges[]
  preview: {
    record: string
    name: string | null
    field: string
    old: string | null
    new: string | null
  }[]
}

export interface SourceGroup {
  /** For this sample: ran (and still good), out of date (`stale`) or `new`. */
  state?: 'ran' | 'stale' | 'new'
  /** When it ran (seconds since the epoch). */
  at?: number | null
  /** What the step did to records, from the last Try. */
  writes?: RecordWrites | null
  origin: 'record' | 'step' | 'loop' | 'start'
  label?: string
  /** For a step: its number (from 1), id and the name it was given. */
  step?: number
  id?: string
  name?: string
  entries: SourceEntry[]
}

export interface RunApproval {
  caused_by: string[]
  secrets: string[]
  network: string | null
  until: string | null
}
