import { describe, it, expect, vi, afterEach } from 'vitest'
import { renderHook } from '@testing-library/react'
import { useFileJobs } from '../../hooks/fileJobs'
import { recordsApi } from '../../api/records'
import { fakeServer, json } from './testSupport'
import { barFromReport, withProgress } from './fileFlows'

afterEach(() => vi.unstubAllGlobals())

describe('a long delete, restore or move', () => {
  it('shows records of records in the status bar and can be stopped', async () => {
    let open!: () => void
    const wait = new Promise<void>((r) => (open = r))
    const calls = fakeServer({
      '/api/records/bulk-delete': async () => {
        await wait
        return json({ deleted: 12400, records: 12400, stopped: true })
      },
      '/api/file-access/progress': () =>
        json({ phase: 'Deleting records', done: 12400, total: 50000 }),
    })
    const jobs = renderHook(() => useFileJobs())

    const running = withProgress(
      'Deleting records…',
      (pid) => recordsApi.deleteMany(['a'], pid),
      true,
      { progressMs: 5 },
    )
    await vi.waitFor(() =>
      expect(jobs.result.current[0]?.progress?.count).toBe('12,400 of 50,000'),
    )
    expect(jobs.result.current[0].title).toBe('Deleting records…')

    jobs.result.current[0].stop?.()
    await vi.waitFor(() =>
      expect(
        calls.some(
          (c) => c.method === 'POST' && /\/progress\/.+\/cancel$/.test(c.path),
        ),
      ).toBe(true),
    )
    open()
    expect(await running).toEqual({
      deleted: 12400,
      records: 12400,
      stopped: true,
    })
    expect(jobs.result.current).toEqual([])
  })

  it('tags the request so the server can report on it', async () => {
    const calls = fakeServer({
      '/api/records/move': json({ roots: 1, records: 1, collection: 'x' }),
      '/api/file-access/progress': () => json({}, 404),
    })
    await withProgress('Moving records…', (pid) =>
      recordsApi.move({ ids: ['a'], to: 'x' }, pid),
    )
    const move = calls.find((c) => c.path.endsWith('/records/move'))
    expect(move).toBeDefined()
  })

  it('fills one bar for the whole action and never goes back', async () => {
    const stages = (current: number) =>
      [
        ['Finding the records', 0, 0.1],
        ['Counting what goes with them', 0.1, 0.3],
        ['Deleting records', 0.3, 1],
      ].map(([label, start, end], i) => ({
        label: label as string,
        start: start as number,
        end: end as number,
        state: (i < current ? 'done' : i === current ? 'current' : 'next') as
          'done' | 'current' | 'next',
      }))
    // What the server reports, poll by poll: a regression (an old answer
    // arriving late) and failed polls among them.
    const reports: (object | null)[] = [
      {
        phase: 'Finding the records',
        done: 0,
        total: 0,
        overall: 0,
        stages: stages(0),
      },
      {
        phase: 'Counting what goes with them',
        done: 2,
        total: 0,
        overall: 0.1,
        stages: stages(1),
      },
      null,
      {
        phase: 'Deleting records',
        done: 500,
        total: 1000,
        overall: 0.65,
        stages: stages(2),
      },
      {
        phase: 'Counting what goes with them',
        done: 2,
        total: 0,
        overall: 0.1,
        stages: stages(1),
      },
      null,
      {
        phase: 'Deleting records',
        done: 900,
        total: 1000,
        overall: 0.93,
        stages: stages(2),
      },
    ]
    let open!: () => void
    const wait = new Promise<void>((r) => (open = r))
    let poll = 0
    fakeServer({
      '/api/records/bulk-delete': async () => {
        await wait
        return json({ deleted: 1, records: 1, stopped: false })
      },
      '/api/file-access/progress': () => {
        const r = reports[Math.min(poll++, reports.length - 1)]
        return r ? json({ finished: false, error: null, ...r }) : json({}, 500)
      },
    })
    const jobs = renderHook(() => useFileJobs())
    const running = withProgress(
      'Deleting records…',
      (pid) => recordsApi.deleteMany(['a'], pid),
      false,
      { progressMs: 5 },
    )
    const seen: number[] = []
    await vi.waitFor(() => {
      const f = jobs.result.current[0]?.progress?.fraction
      if (f !== undefined && seen[seen.length - 1] !== f) seen.push(f)
      expect(f).toBe(0.93)
    })
    for (let i = 1; i < seen.length; i++)
      expect(seen[i]).toBeGreaterThanOrEqual(seen[i - 1])
    expect(jobs.result.current[0].progress?.stages).toHaveLength(3)
    open()
    await running
  })

  it('shimmers only while a stage cannot count yet', () => {
    const base = {
      phase: 'Counting what goes with them',
      done: 3,
      total: 0,
      finished: false,
      error: null,
      overall: 0.2,
      stages: [
        { label: 'A', start: 0, end: 0.2, state: 'done' as const },
        {
          label: 'Counting what goes with them',
          start: 0.2,
          end: 1,
          state: 'current' as const,
        },
      ],
    }
    expect(barFromReport(base, 0.5)).toMatchObject({
      fraction: 0.5,
      waiting: true,
      label: 'Counting what goes with them',
    })
    expect(barFromReport({ ...base, total: 10, done: 5 }, 0)?.waiting).toBe(
      false,
    )
    expect(
      barFromReport({ ...base, overall: null, stages: [] }, 0),
    ).toBeUndefined()
  })
})
