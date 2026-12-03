import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, act, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import userEvent from '@testing-library/user-event'
import { MemoryRouter as Router, Route, Routes } from 'react-router'
import HostedRunsPage from './HostedRunsPage'
import RunPage from './RunPage'
import { countsText } from './hostedRuns'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

const base = {
  trigger: 'manual',
  batch_size: 10,
  created_at: '2026-01-01T00:00:00Z',
  started_at: '2026-01-01T00:00:00Z',
  finished_at: null,
  duration_seconds: null,
  error: null,
  log: null,
  url: null,
}
const json = (b: unknown) =>
  new Response(JSON.stringify(b), {
    headers: { 'Content-Type': 'application/json' },
  })
/** A finished run's page also asks what it changed: answer "nothing". */
const noChanges = {
  kinds: [],
  fields: [],
  fields_partial: false,
  records: [],
  more_records: 0,
  total: 0,
}
const isChanges = (input: RequestInfo | URL) =>
  String(input).includes('/changes')
/** A finished run's records: the one that failed, and why. */
const failedRecords = {
  rows: [
    {
      job_id: 'j',
      record_id: 'abcdef123456',
      name: 'Selection 3',
      kind: null,
      status: 'failed',
      seconds: null,
      batch: 3,
      error: 'bad wav',
      summary: null,
      changes: [],
      more_changes: 0,
    },
  ],
  total: 1,
  statuses: { failed: 1 },
  offset: 0,
  limit: 50,
}
const isRecords = (input: RequestInfo | URL) =>
  String(input).includes('/records')
const wrap = (ui: React.ReactNode, path = '/') => (
  <QueryClientProvider
    client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
  >
    <Router initialEntries={[path]}>{ui}</Router>
  </QueryClientProvider>
)

describe('HostedRunsPage', () => {
  it("lists the host's runs, each linking to its page", async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify([
              {
                id: 'r1',
                workflow: 'ingest',
                status: 'completed',
                trigger: 'manual',
                batch_size: 3,
                created_at: '2026-01-01T00:00:00Z',
                started_at: null,
                finished_at: null,
                duration_seconds: null,
                error: null,
                log: null,
                url: 'https://host.example/runs/r1',
              },
            ]),
            { headers: { 'Content-Type': 'application/json' } },
          ),
      ),
    )
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <HostedRunsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(await screen.findByText('ingest')).toBeInTheDocument()
    // The run has one page, here: no second page to hop to.
    expect(screen.queryByRole('link', { name: 'View run' })).toBeNull()
  })

  it('counts runs by state and shows progress on the running one', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json([
          {
            ...base,
            id: 'a',
            workflow: 'live',
            status: 'running',
            step: 'fit',
            done: 3,
            total: 12,
            steps_done: 1,
            steps_total: 4,
          },
          { ...base, id: 'b', workflow: 'ok', status: 'completed' },
          { ...base, id: 'c', workflow: 'bad', status: 'failed' },
        ]),
      ),
    )
    render(wrap(<HostedRunsPage />))
    await screen.findByText('live')
    expect(
      screen.getByRole('button', { name: 'In progress (1)' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Completed (1)' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Failed (1)' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/Step fit/)).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toHaveAttribute(
      'aria-valuenow',
      '25',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Failed (1)' }))
    expect(screen.queryByText('live')).not.toBeInTheDocument()
    expect(screen.getByText('bad')).toBeInTheDocument()
  })

  it('refreshes while a run is going and ticks its elapsed time', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-01-01T00:00:10Z'))
    const fetchMock = vi.fn(async () =>
      json([{ ...base, id: 'a', workflow: 'live', status: 'running' }]),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(wrap(<HostedRunsPage />))
    await screen.findByText('live')
    expect(screen.getByText(/10s/)).toBeInTheDocument()
    const n = fetchMock.mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(3500))
    expect(fetchMock.mock.calls.length).toBeGreaterThan(n)
    expect(screen.getByText(/13s|14s/)).toBeInTheDocument()
  })

  it('follows a run log and stops asking once it has finished', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let calls = 0
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (isChanges(input)) return json(noChanges)
      calls++
      return json({
        ...base,
        id: 'a',
        workflow: 'live',
        status: calls < 3 ? 'running' : 'completed',
        log: calls < 3 ? 'one' : 'one\ntwo',
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    render(
      wrap(
        <Routes>
          <Route path="/runs/:id" element={<RunPage hosted />} />
        </Routes>,
        '/runs/a',
      ),
    )
    await screen.findByLabelText('Log')
    await act(() => vi.advanceTimersByTimeAsync(2100))
    await act(() => vi.advanceTimersByTimeAsync(2100))
    expect(
      within(screen.getByLabelText('Log')).getByText(/two/),
    ).toBeInTheDocument()
    const done = fetchMock.mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(30000))
    expect(fetchMock.mock.calls.length).toBe(done)
  })
})

describe('countsText', () => {
  it('says what a run was on and changed', () => {
    expect(countsText({ records: 1, changed: 0 })).toBe('1 record, 0 changed')
    expect(countsText({ records: 50, changed: 3 })).toBe(
      '50 records, 3 changed',
    )
    expect(countsText({ runs: 2 })).toBe('2 runs')
    expect(countsText(undefined)).toBe('')
  })
})

describe('RunPage with what the host offers', () => {
  const finished = {
    ...base,
    id: 'a',
    workflow: 'tidy',
    status: 'failed',
    finished_at: '2026-01-01T00:01:00Z',
    url: '/o/n/data/runs/a',
    counts: { records: 3, changed: 1 },
    can_cancel: true,
    can_rerun: true,
    rerun_options: ['only_failed', 'fresh'],
    failed_records: [{ record_id: 'abcdef123456', error: 'bad wav' }],
    steps: [{ step_id: 'fit', status: 'failed', duration_seconds: 4 }],
    log: 'x',
  }
  const page = () =>
    render(
      wrap(
        <Routes>
          <Route path="/runs/:id" element={<RunPage hosted />} />
          <Route path="/runs/:id/other" element={<p>nope</p>} />
        </Routes>,
        '/runs/a',
      ),
    )

  it('shows counts, steps and failed records, and no View run hop', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) =>
        isRecords(input)
          ? json(failedRecords)
          : isChanges(input)
            ? json(noChanges)
            : json(finished),
      ),
    )
    page()
    // A failed run opens on the failed step; the Summary is the first row.
    expect(
      await screen.findByRole('region', { name: 'Fit' }),
    ).toBeInTheDocument()
    await userEvent.click(
      within(screen.getByRole('navigation', { name: 'Run' })).getAllByRole(
        'button',
      )[0],
    )
    expect(await screen.findByText('Failed on 1 record')).toBeInTheDocument()
    expect(screen.getAllByText('Fit').length).toBeGreaterThan(0)
    expect(await screen.findByText('bad wav')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Selection 3' })).toHaveAttribute(
      'href',
      '/records/abcdef123456',
    )
    expect(screen.queryByRole('link', { name: 'View run' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
  })

  it('runs again on the failed records, fresh when asked', async () => {
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, _init?: RequestInit) =>
        String(input).endsWith('/rerun')
          ? json({ ...finished, id: 'b', status: 'pending' })
          : isRecords(input)
            ? json(failedRecords)
            : isChanges(input)
              ? json(noChanges)
              : json(finished),
    )
    vi.stubGlobal('fetch', fetchMock)
    page()
    await userEvent.click(
      within(
        await screen.findByRole('navigation', { name: 'Run' }),
      ).getAllByRole('button')[0],
    )
    await userEvent.click(await screen.findByLabelText('Run fresh'))
    await userEvent.click(
      await screen.findByRole('button', { name: 'Run again on failed' }),
    )
    const call = fetchMock.mock.calls.find((c) =>
      String(c[0]).endsWith('/runs/a/rerun'),
    )!
    expect(JSON.parse(String(call[1]?.body))).toEqual({
      only_failed: true,
      fresh: true,
    })
  })

  it('offers only what the host lists, and Stop while it runs', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json({
          ...finished,
          status: 'running',
          finished_at: null,
          rerun_options: [],
          failed_records: null,
        }),
      ),
    )
    page()
    expect(
      await screen.findByRole('button', { name: 'Stop' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull()
  })

  it('offers no Run again on failed without failed records or the option', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json({ ...finished, failed_records: [], rerun_options: ['fresh'] }),
      ),
    )
    page()
    await screen.findByRole('button', { name: 'Run again' })
    expect(
      screen.queryByRole('button', { name: 'Run again on failed' }),
    ).toBeNull()
    expect(screen.getByLabelText('Run fresh')).toBeInTheDocument()
  })
})

describe('warnings on a host run', () => {
  const warned = {
    ...base,
    id: 'w1',
    workflow: 'tidy',
    status: 'completed',
    outcome: 'completed_with_warnings',
    warning_count: 2,
    finished_at: '2026-01-01T00:01:00Z',
  }

  it('shows completed with warnings as its own badge in the list', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json([warned, { ...warned, id: 'w2', warning_count: 0 }]),
      ),
    )
    render(wrap(<HostedRunsPage />))
    expect(
      await screen.findByText(/Finished with problems/),
    ).toBeInTheDocument()
    expect(screen.getAllByText('Done')).toHaveLength(1)
  })

  it('lists the warnings by record on the run page', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) =>
        isChanges(input)
          ? json(noChanges)
          : json({
              ...warned,
              log: 'x',
              warnings: [
                {
                  level: 'warn',
                  step: 'check',
                  message: 'odd rate',
                  record: null,
                },
                {
                  level: 'warn',
                  step: 'check',
                  message: 'no name',
                  record: 'r-1',
                },
              ],
            }),
      ),
    )
    render(
      wrap(
        <Routes>
          <Route path="/runs/:id" element={<RunPage hosted />} />
        </Routes>,
        '/runs/w1',
      ),
    )
    expect(
      await screen.findByRole('heading', { name: '2 warnings' }),
    ).toBeInTheDocument()
    const section = screen.getByLabelText('Warnings')
    expect(within(section).getByText(/odd rate/)).toBeInTheDocument()
    expect(within(section).getByText(/no name/)).toBeInTheDocument()
    expect(within(section).getByText('This run')).toBeInTheDocument()
  })
})
