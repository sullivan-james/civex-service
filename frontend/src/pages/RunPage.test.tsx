import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import RunPage from './RunPage'

afterEach(() => vi.unstubAllGlobals())

const json = (b: unknown) =>
  new Response(JSON.stringify(b), {
    headers: { 'Content-Type': 'application/json' },
  })

const run = {
  id: 'run-1',
  workflow: 'tidy',
  status: 'completed',
  trigger: 'manual',
  batch_size: 1,
  created_at: '2026-01-01T00:00:00Z',
  started_at: '2026-01-01T00:00:00Z',
  finished_at: '2026-01-01T00:00:05Z',
  duration_seconds: 5,
  error: null,
  log: null,
  url: null,
  started_by: 'ann',
  minutes: 2.5,
  runner_class: 'small',
  can_undo: true,
  may_see_details: true,
  steps: [
    {
      step_id: 'fit',
      status: 'completed',
      duration_seconds: 4,
      records: { success: 117, failed: 2 },
      error: null,
    },
  ],
}

const changes = {
  kinds: [{ kind: 'doc', added: 0, changed: 2, deleted: 0, restored: 0 }],
  fields: [{ field: 'title', label: 'Title', count: 2 }],
  fields_partial: false,
  records: [
    {
      record_id: 'rec-1',
      name: 'First',
      action: 'changed',
      kind: 'doc',
      fields: [{ field: 'title', label: 'Title', before: 'old', after: 'new' }],
      more_fields: 0,
    },
  ],
  more_records: 1,
  total: 2,
}

const revert = (applied: number) => ({
  batch_id: 'b',
  entries: 2,
  applied,
  conflicts: 1,
  same: 0,
  left: 0,
  reasons: [],
  records: 2,
})

function page(fetchMock: ReturnType<typeof vi.fn>, hosted = false) {
  vi.stubGlobal('fetch', fetchMock)
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter initialEntries={['/runs/run-1']}>
        <Routes>
          <Route path="/runs/:id" element={<RunPage hosted={hosted} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function answer(extra: Record<string, unknown> = {}) {
  return vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
    const url = String(input)
    if (url.includes('/changes')) return json(changes)
    if (url.includes('/undo')) return json(revert(2))
    if (url.includes('/artifacts')) return json([])
    if (url.includes('/workflows')) return json([])
    return json({ ...run, ...extra })
  })
}

describe('RunPage', () => {
  it('says who started it, what it cost, how each step went and what it changed', async () => {
    page(answer(), true)
    expect(await screen.findByText('by ann')).toBeInTheDocument()
    expect(screen.getByText('2.5 runner minutes (small)')).toBeInTheDocument()
    expect(screen.getByText(/119 records · 2 failed/)).toBeInTheDocument()
    const impact = await screen.findByLabelText('What it changed')
    expect(
      within(impact).getByText('Updated Title on 2 docs'),
    ).toBeInTheDocument()
    await userEvent.click(within(impact).getByRole('button', { name: 'View' }))
    const table = within(impact).getByRole('table', { name: 'Changes to doc' })
    expect(within(table).getByText('old → new')).toBeInTheDocument()
    expect(within(table).getByRole('link', { name: 'First' })).toHaveAttribute(
      'href',
      '/records/rec-1',
    )
    expect(within(impact).getByText('and 1 more change')).toBeInTheDocument()
  })

  it('undoes the run after saying what it would do', async () => {
    const fetchMock = answer()
    page(fetchMock)
    await userEvent.click(
      await screen.findByRole('button', { name: 'Undo this run' }),
    )
    expect(
      await screen.findByText(/2 records get their old values back/),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox'))
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Undone: 2 changes put back.',
    )
    const post = fetchMock.mock.calls.find(
      ([u, i]) => String(u).includes('/undo') && i?.method === 'POST',
    )
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ force: true })
  })

  it('offers no undo, and no details, when it may not be asked', async () => {
    page(answer({ can_undo: false, may_see_details: false }), true)
    await screen.findByText('by ann')
    expect(screen.queryByLabelText('What it changed')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Undo this run' })).toBeNull()
  })

  it('shows what a failed run changed: on a host, the records that went through', async () => {
    page(answer({ status: 'failed', error: 'boom' }), true)
    expect(await screen.findByText('boom')).toBeInTheDocument()
    expect(await screen.findByLabelText('What it changed')).toBeInTheDocument()
  })
})
