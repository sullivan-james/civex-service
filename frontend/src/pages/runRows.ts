import type { RunRow, RunStepDetail } from '../api/workflows'
import { APPLY_PLUGIN } from './runSummary'
import { stepName } from '../utils/workflowFlow'

/** How a row on a run's page looks: grey waiting, amber going, green done,
 * red failed, a grey dash skipped, amber warning (done, but something was
 * left out or waits for someone), plain for the Summary while it goes. */
export type RowState =
  'waiting' | 'running' | 'done' | 'failed' | 'skipped' | 'warning' | 'plain'

export interface RunPageRow {
  id: string
  kind: 'summary' | 'setup' | 'step' | 'save'
  label: string
  state: RowState
  /** How long it took, when it has ended. */
  seconds?: number | null
  /** When it started, to count while it goes. */
  since?: string | null
  /** "12 of 40 records". */
  detail?: string
  step?: RunStepDetail
}

export const SUMMARY = 'summary'
export const SETUP = 'setup'
export const SAVE = 'save'

/** A run that has not got as far as a runner: shown in the header, not as a
 * row. */
export const notStarted = (run: RunRow) =>
  (run.status === 'pending' || run.status === 'running') &&
  (run.stage === 'queued' ||
    run.stage === 'gathering' ||
    run.stage === 'no_runner' ||
    run.stage === 'waiting_for_runner')

const PROGRAM = 'civex.step'

const STATE: Record<string, RowState> = {
  pending: 'waiting',
  running: 'running',
  completed: 'done',
  success: 'done',
  failed: 'failed',
  error: 'failed',
  timed_out: 'failed',
  timeout: 'failed',
  skipped: 'skipped',
  cancelled: 'skipped',
}

const hasEnv = (st: RunStepDetail) =>
  !!st.built ||
  Object.keys(st.environment ?? {}).length > 0 ||
  (st.setup_log?.length ?? 0) > 0

/** A setup command that exited non-zero: the step never ran. */
const setupFailed = (st: RunStepDetail) =>
  (st.built?.setup ?? []).some((c) => c.exit_code != null && c.exit_code !== 0)

const recordsOf = (st: RunStepDetail) =>
  Object.values(st.records ?? {}).reduce((a, b) => a + b, 0)

/** The rows of a run's page, top to bottom: Summary, Set up environment (when
 * a step runs in one), each step in the workflow's order, then Save changes
 * (or Waiting for review). */
/** Whether a step that ended left a warning or something not saved. */
function warned(run: RunRow, st: RunStepDetail): boolean {
  return (
    (run.warnings ?? []).some((n) => n.step === st.step_id) ||
    (st.problems ?? []).length > 0 ||
    (st.saved?.not_saved ?? 0) > 0
  )
}

export function runRows(run: RunRow): RunPageRow[] {
  const active = run.status === 'pending' || run.status === 'running'
  const all = run.steps ?? []
  const saving = all.filter((s) => s.plugin === APPLY_PLUGIN)
  const steps = all.filter((s) => s.plugin !== APPLY_PLUGIN)
  const records = run.total ?? (run.batch_size > 1 ? run.batch_size : null)
  const rows: RunPageRow[] = [
    {
      id: SUMMARY,
      kind: 'summary',
      label: 'Summary',
      state: notStarted(run) ? 'waiting' : active ? 'plain' : endState(run),
    },
  ]

  const started = steps.some((s) => s.status !== 'pending')
  const broken = steps.find(setupFailed)
  const env = broken ?? steps.find(hasEnv)
  // While the environment is set up, a step a runner has claimed has not
  // started: only the Set up environment row goes.
  const preparing = active && run.stage === 'preparing'
  if (env || run.has_setup || steps.some((s) => s.plugin === PROGRAM)) {
    rows.push({
      id: SETUP,
      kind: 'setup',
      label: preparing ? 'Setting up environment' : 'Set up environment',
      state: broken
        ? 'failed'
        : preparing
          ? 'running'
          : env || started
            ? 'done'
            : active
              ? 'waiting'
              : 'skipped',
      seconds: env ? (env.prepared_seconds ?? env.built?.setup_seconds) : null,
      since: preparing ? (run.stage_since ?? null) : null,
      step: env,
    })
  }

  for (const st of steps) {
    const raw: RowState = STATE[st.status] ?? 'waiting'
    // A step whose environment could not be set up never ran.
    const state: RowState =
      setupFailed(st) && raw !== 'done'
        ? 'skipped'
        : preparing && st.status === 'running'
          ? 'waiting'
          : raw === 'done' && warned(run, st)
            ? 'warning'
            : raw
    const n = recordsOf(st)
    rows.push({
      id: `step:${st.step_id}`,
      kind: 'step',
      label: st.name || stepName(st.step_id),
      state,
      seconds: st.duration_seconds > 0 ? st.duration_seconds : null,
      since: state === 'running' ? (st.started_at ?? null) : null,
      detail:
        state === 'running' && records && records > 1
          ? `${Math.min(n, records).toLocaleString()} of ${records.toLocaleString()} records`
          : undefined,
      step: st,
    })
  }

  rows.push(saveRow(run, steps, saving[0], active))
  return rows
}

function endState(run: RunRow): RowState {
  if (run.status === 'failed') return 'failed'
  if (run.status === 'completed')
    return (run.not_allowed_count ?? 0) > 0 ? 'warning' : 'done'
  if (run.status === 'review') return 'warning'
  return 'skipped'
}

function saveRow(
  run: RunRow,
  steps: RunStepDetail[],
  apply: RunStepDetail | undefined,
  active: boolean,
): RunPageRow {
  const base = {
    id: SAVE,
    kind: 'save' as const,
    seconds: run.saving_seconds ?? apply?.duration_seconds ?? null,
    step: apply,
  }
  if (run.status === 'review')
    return { ...base, label: 'Waiting for review', state: 'warning' }
  const label = 'Save changes'
  if (!active && (run.not_allowed_count ?? 0) > 0)
    return { ...base, label, state: 'warning' }
  const going = active ? run.saving_progress : null
  const stepsDone =
    steps.length > 0 && steps.every((s) => STATE[s.status] === 'done')
  // A run of many records saves one record at a time while its steps go on:
  // its count is the step rows', not this one's.
  if (going && (going.total > 1 || stepsDone))
    return {
      ...base,
      label,
      state: 'running',
      detail:
        going.total > 1
          ? `${Math.min(going.done, going.total).toLocaleString()} of ${going.total.toLocaleString()} records`
          : undefined,
    }
  if (apply && apply.status !== 'pending')
    return { ...base, label, state: STATE[apply.status] ?? 'waiting' }
  if (active)
    return { ...base, label, state: stepsDone ? 'running' : 'waiting' }
  if (run.status === 'completed') return { ...base, label, state: 'done' }
  return { ...base, label, state: 'skipped' }
}

/** The row to show when the person has not picked one: while the run goes,
 * the row in progress (else the one shown before, else the Summary); once it
 * has ended, the failed row, else the Summary. */
export function autoPick(rows: RunPageRow[], ended: boolean, before?: string) {
  if (ended) {
    const failed = rows.find(
      (r) => r.kind !== 'summary' && r.state === 'failed',
    )
    return failed?.id ?? SUMMARY
  }
  const going = rows.find((r) => r.kind !== 'summary' && r.state === 'running')
  if (going) return going.id
  if (before && rows.some((r) => r.id === before)) return before
  return SUMMARY
}
