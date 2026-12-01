import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import { ToastProvider } from '../components/ui'
import WorkflowRunOnPage from './WorkflowRunOnPage'
import type { RunOnState } from '../utils/runOn'

const json = (body: unknown) =>
  new Response(JSON.stringify(body), {
    headers: { 'Content-Type': 'application/json' },
  })

let posts: { url: string; body: unknown }[]

beforeEach(() => {
  posts = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://x')
      if (init?.method === 'POST' && url.pathname.endsWith('/run-many')) {
        posts.push({ url: url.pathname, body: JSON.parse(String(init.body)) })
        return json({
          started: [],
          skipped: [{ id: 'rec-1', reason: 'its file is not uploaded yet' }],
          runs: 2,
          records: 2,
        })
      }
      if (url.pathname === '/api/workflows')
        return json([
          {
            name: 'Stats',
            description: null,
            steps: 1,
            filename: 'stats.yaml',
            stem: 'stats',
            record_schema: 'selection',
            inputs: null,
            runs_on: [],
            enabled: true,
          },
        ])
      if (url.pathname === '/api/collections')
        return json([{ id: 'c1', name: 'Sea' }])
      if (url.pathname === '/api/collections/Sea/record-counts')
        return json({ selection: 6, recording: 266 })
      return json([])
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

function renderIt(state?: RunOnState) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter
          initialEntries={[{ pathname: '/workflows/stats/run', state }]}
        >
          <Routes>
            <Route
              path="/workflows/:stem/run"
              element={<WorkflowRunOnPage />}
            />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

describe('Run on…', () => {
  it('says the count of what the explorer chose, runs it, and offers the skipped again', async () => {
    renderIt({ selection: { ids: ['a', 'b'] }, count: 2 })
    const run = await screen.findByRole('button', { name: 'Run on 2 records' })
    await userEvent.click(run)
    expect(await screen.findByText('Started on 2 records')).toBeTruthy()
    expect(posts[0]).toMatchObject({
      url: '/api/workflows/Stats/run-many',
      body: { record_ids: ['a', 'b'] },
    })
    await userEvent.click(
      screen.getByRole('button', { name: 'Run again on skipped' }),
    )
    await waitFor(() => expect(posts).toHaveLength(2))
    expect(posts[1].body).toEqual({ record_ids: ['rec-1'] })
  })

  it('counts only the kind the workflow works on', async () => {
    renderIt()
    expect(
      await screen.findByRole('button', { name: 'Run on 6 records' }),
    ).toBeTruthy()
  })
})
