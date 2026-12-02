import type { RunChanges, RunRow } from '../api/workflows'
import { firstLine } from '../utils/stepGave'

const plural = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`

/** What a run came to, as the page's tiles. `null`: not known. */
export interface RunTally {
  created: number | null
  updated: number | null
  unchanged: number | null
  notSaved: number | null
  failed: number | null
}

/** Created and updated from what the run wrote (its history) when read, else
 * from what its steps said they saved; unchanged and not saved from its steps;
 * failed from the host's count or its failed records. */
export function runTally(run: RunRow, changes?: RunChanges | null): RunTally {
  const saved = (run.steps ?? []).map((s) => s.saved).filter((s) => !!s)
  const sum = (k: 'created' | 'updated' | 'unchanged' | 'not_saved') =>
    saved.length ? saved.reduce((a, s) => a + (s[k] ?? 0), 0) : null
  const kinds = changes?.kinds ?? null
  return {
    created: kinds ? kinds.reduce((a, k) => a + k.added, 0) : sum('created'),
    updated: kinds ? kinds.reduce((a, k) => a + k.changed, 0) : sum('updated'),
    unchanged: sum('unchanged'),
    notSaved: sum('not_saved'),
    failed:
      run.failed ?? (run.failed_records ? run.failed_records.length : null),
  }
}

/** The run in one sentence: where it stands or what it came to. */
export function verdictText(run: RunRow, t: RunTally): string {
  const of = run.total ? ` of ${plural(run.total, 'record')}` : ''
  const failed = t.failed ?? 0
  const wrote = (t.created ?? 0) + (t.updated ?? 0)
  switch (run.status) {
    case 'pending':
      return 'Waiting to start'
    case 'running':
      return run.done != null && run.total
        ? `Working: ${run.done.toLocaleString()} of ${plural(run.total, 'record')} done`
        : 'Working'
    case 'cancelled':
      return run.done != null && run.total
        ? `Stopped after ${run.done.toLocaleString()}${of}`
        : 'Stopped'
    case 'failed':
      if (failed > 0)
        return `Failed on ${of ? `${failed.toLocaleString()}${of}` : plural(failed, 'record')}`
      return run.error ? `Failed: ${firstLine(run.error)}` : 'Failed'
    case 'review':
      return 'Waiting for review'
    case 'approval':
      return 'Waiting for approval to run'
    case 'not_started':
      return run.error ? `Not started: ${firstLine(run.error)}` : 'Not started'
    case 'rejected':
      return 'Rejected: nothing saved'
    case 'expired':
      return 'Not reviewed in time: nothing saved'
    default: {
      const saved =
        wrote > 0
          ? `Saved ${plural(wrote, 'record')}${t.created ? ` (${t.created.toLocaleString()} new)` : ''}`
          : 'Done: nothing changed'
      return failed > 0
        ? `${saved}; ${failed.toLocaleString()}${of} failed`
        : saved
    }
  }
}

const STARTED: Record<string, string> = {
  record_created: 'Started when a record was added',
  record_updated: 'Started when a record changed',
  schedule: 'Started on its schedule',
  workflow_finished: 'Started after another workflow',
}

/** Why the run happened, without the link to the run it repeats:
 * "Run again by jamie on 25 records". */
export function whyText(run: RunRow): string {
  const how = run.rerun_of ? 'Run again' : (STARTED[run.trigger] ?? 'Started')
  const by = run.started_by ? ` by ${run.started_by}` : ''
  const on = run.total ? ` on ${plural(run.total, 'record')}` : ''
  return `${how}${by}${on}`
}

/** Where a run's step time went: waiting for a runner, getting ready,
 * running, saving (seconds, summed over its steps, so not wall time). */
export interface RunPhases {
  waiting: number
  preparing: number
  running: number
  saving: number
}

/** The figures the run page shows under its tiles; each null when not known. */
export interface RunStats {
  minutes: number | null
  phases: RunPhases | null
  perMinute: number | null
  slowest: { step: string; seconds: number } | null
  memory: { peak: number; given: number | null } | null
  cpu: { used: number; given: number | null } | null
}

/** An old run's Save to record step (saving is no longer a step). */
export const APPLY_PLUGIN = 'civex.apply@1'

export function runStats(run: RunRow): RunStats {
  const steps = run.steps ?? []
  let phases: RunPhases | null = null
  if (steps.length) {
    phases = { waiting: 0, preparing: 0, running: 0, saving: 0 }
    for (const s of steps) {
      phases.waiting += s.waited_seconds ?? 0
      phases.preparing += s.prepared_seconds ?? 0
      if (s.plugin === APPLY_PLUGIN) phases.saving += s.duration_seconds ?? 0
      else phases.running += s.duration_seconds ?? 0
    }
    // Saving is the run's own last phase; an old run's Save step counted above.
    phases.saving += run.saving_seconds ?? 0
    if (Object.values(phases).every((v) => v <= 0)) phases = null
  }
  const records = run.counts?.records ?? run.total ?? null
  const secs = run.duration_seconds
  const perMinute = records && secs && secs > 0 ? records / (secs / 60) : null
  const timed = steps.filter((s) => (s.duration_seconds ?? 0) > 0)
  const top = timed.reduce<(typeof steps)[number] | null>(
    (a, s) => (!a || s.duration_seconds > a.duration_seconds ? s : a),
    null,
  )
  let memory: RunStats['memory'] = null
  let cpu: RunStats['cpu'] = null
  for (const s of steps) {
    const b = s.built
    if (
      b?.peak_memory_mb != null &&
      (!memory || b.peak_memory_mb > memory.peak)
    )
      memory = { peak: b.peak_memory_mb, given: b.memory_mb ?? null }
    if (b?.cpu_seconds != null && s.duration_seconds > 0) {
      const used = b.cpu_seconds / s.duration_seconds
      if (!cpu || used > cpu.used) cpu = { used, given: b.cpu ?? null }
    }
  }
  return {
    minutes: run.minutes ?? null,
    phases,
    perMinute,
    slowest:
      top && timed.length > 1
        ? { step: top.step_id, seconds: top.duration_seconds }
        : null,
    memory,
    cpu,
  }
}
