import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import { ToastProvider } from '../components/ui/ToastProvider'
import RecordDetailPage from './RecordDetailPage'

afterEach(() => vi.unstubAllGlobals())

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

const field = (name: string) => ({
  id: name,
  name,
  label: null,
  type: 'string',
  required: false,
  restrictions: {},
  default: null,
  position: null,
})
const BOOK = {
  id: 'book',
  name: 'book',
  label: null,
  description: null,
  parent_id: null,
  display_template: null,
  fields: [field('title'), field('status')],
  deleted_at: null,
}
const record = (data: Record<string, unknown>) => ({
  id: 'b1',
  dataset_id: 'c1',
  schema_name: 'book',
  parent_record_id: null,
  data,
  natural_name: 'Book 1',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  deleted_at: null,
  reference_labels: null,
  ancestors: [],
})

/** The book page; `patch` answers each save (in order). Once a save has been
 * sent the record reads as `after` (what someone else left there). */
function renderPage(
  patch: Response[],
  after: Record<string, unknown> = { title: 'Dune', status: 'on shelf' },
) {
  const saves: Record<string, unknown>[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://x').pathname
      if (path === '/api/records/b1' && init?.method === 'PATCH') {
        saves.push(JSON.parse(String(init.body)))
        return patch.shift() ?? json(record({}))
      }
      if (path === '/api/records/b1')
        return json(
          record(saves.length ? after : { title: 'Dune', status: 'on shelf' }),
        )
      if (path === '/api/collections/c1')
        return json({
          id: 'c1',
          name: 'library',
          timezone: null,
          scope: 'local',
        })
      if (path === '/api/schemas') return json([BOOK])
      if (path === '/api/store/volumes') return json([])
      if (path.endsWith('/record-counts')) return json({})
      if (path === '/api/workflows' || path === '/api/jobs') return json([])
      return json({})
    }),
  )
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/records/b1']}>
          <Routes>
            <Route path="/records/:id" element={<RecordDetailPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
  return saves
}

async function edit(from: string, to: string) {
  await userEvent.click(await screen.findByText(from))
  const input = await screen.findByDisplayValue(from)
  await userEvent.clear(input)
  await userEvent.type(input, `${to}{Enter}`)
}

describe('editing a field on a record page', () => {
  it('sends only the field changed, with what it held when the edit began', async () => {
    const saves = renderPage([
      json(record({ title: 'Dune Messiah', status: 'on shelf' })),
    ])
    await edit('Dune', 'Dune Messiah')

    await vi.waitFor(() => expect(saves).toHaveLength(1))
    expect(saves[0]).toEqual({
      data: { title: 'Dune Messiah' },
      base: { title: 'Dune' },
      merge: true,
    })
  })

  it('shows both values when someone else changed the field meanwhile', async () => {
    const saves = renderPage([
      json(
        {
          detail: 'Changed by someone else since this edit began: status',
          code: 'conflict_moved',
          current: { status: 'on loan' },
        },
        409,
      ),
      json(record({ title: 'Dune', status: 'lost' })),
    ])
    await edit('on shelf', 'lost')

    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.getByTestId('clash-theirs').textContent).toBe('on loan')
    expect(screen.getByTestId('clash-yours').textContent).toBe('lost')

    // Taking theirs' place is checked against theirs, so a third change is
    // still caught.
    await userEvent.click(screen.getByRole('button', { name: 'Use yours' }))
    await vi.waitFor(() => expect(saves).toHaveLength(2))
    expect(saves[1]).toEqual({
      data: { status: 'lost' },
      base: { status: 'on loan' },
      merge: true,
    })
  })

  it('keeps theirs without saving again, and shows theirs', async () => {
    const saves = renderPage(
      [
        json(
          {
            detail: 'x',
            code: 'conflict_moved',
            current: { status: 'on loan' },
          },
          409,
        ),
      ],
      { title: 'Dune', status: 'on loan' },
    )
    await edit('on shelf', 'lost')
    await userEvent.click(
      await screen.findByRole('button', { name: 'Keep theirs' }),
    )
    expect(screen.queryByRole('alert')).toBeNull()
    expect(await screen.findByText('on loan')).toBeTruthy()
    expect(screen.queryByText('lost')).toBeNull()
    expect(saves).toHaveLength(1)
  })

  it('says it was not saved when a clash does not name the field', async () => {
    renderPage([
      json(
        {
          detail: 'Changed by someone else since this edit began: title',
          code: 'conflict_moved',
          current: { title: 'Children of Dune' },
        },
        409,
      ),
    ])
    await edit('on shelf', 'lost')
    expect(
      await screen.findByText(/Changed by someone else since this edit began/),
    ).toBeTruthy()
  })
})
