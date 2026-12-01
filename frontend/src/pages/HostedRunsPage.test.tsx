import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, act, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import userEvent from '@testing-library/user-event'
import { MemoryRouter as Router, Route, Routes } from 'react-router'
import HostedRunsPage from './HostedRunsPage'
import HostedRunDetailPage from './HostedRunDetailPage'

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
    expect(screen.getByRole('link', { name: 'View run' })).toHaveAttribute(
      'href',
      'https://host.example/runs/r1',
    )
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
    const fetchMock = vi.fn(async () => {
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
          <Route path="/runs/:id" element={<HostedRunDetailPage />} />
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
