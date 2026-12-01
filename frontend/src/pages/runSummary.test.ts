import { describe, it, expect } from 'vitest'
import type { RunRow } from '../api/workflows'
import { runTally, verdictText, whyText } from './runSummary'

const base = {
  id: 'r',
  workflow: 'w',
  status: 'completed',
  trigger: 'manual',
  batch_size: 1,
  created_at: '',
  started_at: null,
  finished_at: null,
  duration_seconds: null,
  error: null,
  log: null,
  url: null,
} as RunRow
const saved = (created: number, updated: number, not_saved = 0) =>
  ({
    step_id: 's',
    status: 'success',
    duration_seconds: 1,
    error: null,
    saved: {
      created,
      updated,
      unchanged: 1,
      not_saved,
      not_for_step: 0,
      unit: 'record',
    },
  }) as NonNullable<RunRow['steps']>[number]

describe('run summary', () => {
  it('sums what the steps saved when the history is not read', () => {
    const run = { ...base, steps: [saved(3, 22, 2)], failed: 0 }
    const t = runTally(run)
    expect(t).toEqual({
      created: 3,
      updated: 22,
      unchanged: 1,
      notSaved: 2,
      failed: 0,
    })
    expect(verdictText(run, t)).toBe('Saved 25 records (3 new)')
  })

  it('says how a run that did not finish well ended', () => {
    const t = runTally({ ...base, failed: 3 })
    expect(verdictText({ ...base, status: 'failed', total: 25 }, t)).toBe(
      'Failed on 3 of 25 records',
    )
    expect(
      verdictText(
        { ...base, status: 'failed', error: '\nboom\nmore' },
        runTally(base),
      ),
    ).toBe('Failed: boom')
    expect(
      verdictText(
        { ...base, status: 'cancelled', done: 4, total: 9 },
        runTally(base),
      ),
    ).toBe('Stopped after 4 of 9 records')
    expect(
      verdictText(
        { ...base, failed: 2, total: 5 },
        runTally({ ...base, failed: 2 }),
      ),
    ).toBe('Done: nothing changed; 2 of 5 records failed')
  })

  it('says why it ran', () => {
    expect(
      whyText({ ...base, rerun_of: 'x', started_by: 'jamie', total: 25 }),
    ).toBe('Run again by jamie on 25 records')
    expect(whyText({ ...base, trigger: 'schedule' })).toBe(
      'Started on its schedule',
    )
  })
})
