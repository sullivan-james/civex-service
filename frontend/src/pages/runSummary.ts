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
        return `Failed on ${failed.toLocaleString()}${of || ' records'}`
      return run.error ? `Failed: ${firstLine(run.error)}` : 'Failed'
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
