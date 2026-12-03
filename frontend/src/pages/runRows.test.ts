import { describe, expect, it } from 'vitest'
import type { RunRow } from '../api/workflows'
import { autoPick, notStarted, runRows, SETUP, SUMMARY } from './runRows'

const run = (over: Partial<RunRow> = {}): RunRow => ({
  id: 'r1',
  workflow: 'Tidy names',
  status: 'running',
  trigger: 'manual',
  batch_size: 40,
  created_at: '2026-12-02T10:00:00Z',
  started_at: '2026-12-02T10:00:05Z',
  finished_at: null,
  duration_seconds: null,
  error: null,
  log: null,
  url: null,
  ...over,
})

const last = <T>(xs: T[]) => xs[xs.length - 1]

const step = (
  step_id: string,
  status: string,
  over: Record<string, unknown> = {},
) => ({ step_id, status, duration_seconds: 0, ...over })

describe('runRows', () => {
  it('a step that ended with a warning or something not saved is amber', () => {
    const rows = runRows(
      run({
        status: 'completed',
        warnings: [
          { level: 'warn', step: 'files', message: 'odd', record: null },
        ],
        steps: [
          step('files', 'completed', { plugin: 'civex.step' }),
          step('rows', 'completed', {
            plugin: 'civex.step',
            saved: { created: 1, updated: 0, unchanged: 0, not_saved: 2 },
          }),
          step('tidy', 'completed', { plugin: 'civex.step' }),
        ],
      }) as RunRow,
    )
    expect(
      rows.filter((r) => r.kind === 'step').map((r) => [r.label, r.state]),
    ).toEqual([
      ['Files', 'warning'],
      ['Rows', 'warning'],
      ['Tidy', 'done'],
    ])
  })

  it('lists every step from the start, the one going counted on the records', () => {
    const rows = runRows(
      run({
        stage: 'running',
        total: 40,
        steps: [
          step('read', 'completed', {
            plugin: 'civex.step',
            duration_seconds: 4,
            built: { setup: [], packages: [], packages_more: 0 },
            prepared_seconds: 12,
          }),
          step('clean', 'running', {
            name: 'Clean names',
            plugin: 'civex.step',
            started_at: '2026-12-02T10:01:00Z',
            records: { success: 12 },
          }),
          step('check', 'pending', { plugin: 'civex.step' }),
        ],
      }),
    )
    expect(rows.map((r) => [r.label, r.state])).toEqual([
      ['Summary', 'plain'],
      ['Set up environment', 'done'],
      ['Read', 'done'],
      ['Clean names', 'running'],
      ['Check', 'waiting'],
      ['Save changes', 'waiting'],
    ])
    expect(rows[1].seconds).toBe(12)
    expect(rows[3].detail).toBe('12 of 40 records')
    expect(rows[3].since).toBe('2026-12-02T10:01:00Z')
    expect(autoPick(rows, false)).toBe('step:clean')
  })

  it('before a runner: no rows going, Summary grey and picked', () => {
    const r = run({
      status: 'pending',
      stage: 'waiting_for_runner',
      steps: [step('clean', 'pending', { plugin: 'civex.step' })],
    })
    const rows = runRows(r)
    expect(notStarted(r)).toBe(true)
    expect(rows.map((x) => x.state)).toEqual([
      'waiting',
      'waiting',
      'waiting',
      'waiting',
    ])
    expect(autoPick(rows, false)).toBe(SUMMARY)
  })

  it('setting up is the row going', () => {
    const rows = runRows(
      run({
        stage: 'preparing',
        stage_since: '2026-12-02T10:00:10Z',
        // A runner has claimed the step, which is setting up its environment.
        steps: [step('clean', 'running', { plugin: 'civex.step' })],
      }),
    )
    expect(rows.find((x) => x.id === 'step:clean')!.state).toBe('waiting')
    const setup = rows.find((x) => x.id === SETUP)!
    expect(setup.label).toBe('Setting up environment')
    expect(setup.state).toBe('running')
    expect(setup.since).toBe('2026-12-02T10:00:10Z')
    expect(autoPick(rows, false)).toBe(SETUP)
  })

  it('no environment row for built-in steps only', () => {
    const rows = runRows(run({ steps: [step('fill', 'running')] }))
    expect(rows.some((x) => x.id === SETUP)).toBe(false)
  })

  it('between two steps keeps the row it followed', () => {
    const rows = runRows(
      run({ steps: [step('a', 'completed'), step('b', 'pending')] }),
    )
    expect(autoPick(rows, false, 'step:a')).toBe('step:a')
  })

  it('saving once every step is done', () => {
    const rows = runRows(
      run({ steps: [step('a', 'completed'), step('b', 'completed')] }),
    )
    expect(last(rows).state).toBe('running')
  })

  it('ended: picks the failed row, else the Summary', () => {
    const failed = runRows(
      run({
        status: 'failed',
        steps: [
          step('a', 'completed'),
          step('b', 'failed'),
          step('c', 'skipped'),
        ],
      }),
    )
    expect(last(failed).state).toBe('skipped')
    expect(autoPick(failed, true)).toBe('step:b')
    const done = runRows(
      run({ status: 'completed', steps: [step('a', 'completed')] }),
    )
    expect(last(done).state).toBe('done')
    expect(autoPick(done, true)).toBe(SUMMARY)
  })

  it('changes not allowed leave Save changes and the Summary amber', () => {
    const rows = runRows(
      run({
        status: 'completed',
        not_allowed_count: 479,
        steps: [step('a', 'completed')],
      }),
    )
    expect(rows[0].state).toBe('warning')
    expect(last(rows).state).toBe('warning')
  })

  it('a run held for review ends on Waiting for review', () => {
    const rows = runRows(
      run({ status: 'review', steps: [step('a', 'completed')] }),
    )
    expect(last(rows).label).toBe('Waiting for review')
    expect(last(rows).state).toBe('warning')
  })

  it('the saving step is the Save changes row, not a step', () => {
    const rows = runRows(
      run({
        status: 'completed',
        steps: [
          step('a', 'completed'),
          step('apply', 'completed', {
            plugin: 'civex.apply@1',
            duration_seconds: 2,
          }),
        ],
      }),
    )
    expect(rows.map((r) => r.label)).toEqual(['Summary', 'A', 'Save changes'])
    expect(last(rows).step?.step_id).toBe('apply')
  })

  it('a queued run with program steps shows Set up environment waiting', () => {
    const rows = runRows(
      run({ status: 'pending', stage: 'queued', has_setup: true, steps: [] }),
    )
    expect(rows.find((r) => r.id === SETUP)?.state).toBe('waiting')
    const waiting = runRows(
      run({
        stage: 'waiting_for_runner',
        has_setup: true,
        steps: [step('a', 'pending')],
      }),
    )
    expect(waiting.find((r) => r.id === SETUP)?.state).toBe('waiting')
  })

  it('a setup command that failed: setup red, its step skipped, picked', () => {
    const rows = runRows(
      run({
        status: 'failed',
        steps: [
          step('a', 'failed', {
            plugin: 'civex.step',
            built: {
              setup: [{ command: 'fetch deps', exit_code: 22 }],
              packages: [],
              packages_more: 0,
            },
          }),
          step('b', 'skipped', { plugin: 'civex.step' }),
        ],
      }),
    )
    expect(rows.map((r) => [r.label, r.state])).toEqual([
      ['Summary', 'failed'],
      ['Set up environment', 'failed'],
      ['A', 'skipped'],
      ['B', 'skipped'],
      ['Save changes', 'skipped'],
    ])
    expect(autoPick(rows, true)).toBe(SETUP)
  })

  it('a step that ended in error is red', () => {
    const rows = runRows(run({ status: 'failed', steps: [step('a', 'error')] }))
    expect(rows[1].state).toBe('failed')
    expect(autoPick(rows, true)).toBe('step:a')
  })

  it('saving says how far it has got', () => {
    const rows = runRows(
      run({
        stage: 'running',
        steps: [step('a', 'completed')],
        saving_progress: { done: 1200, total: 5000 },
      }),
    )
    expect(last(rows).state).toBe('running')
    expect(last(rows).detail).toBe('1,200 of 5,000 records')
    expect(autoPick(rows, false)).toBe('save')
  })

  it("one record's save while the steps go on leaves Save changes waiting", () => {
    const rows = runRows(
      run({
        stage: 'running',
        steps: [step('a', 'running')],
        saving_progress: { done: 0, total: 1 },
      }),
    )
    expect(last(rows).state).toBe('waiting')
  })
})
