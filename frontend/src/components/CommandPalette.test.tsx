import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { CommandPalette } from './CommandPalette'
import { parseTargets, pinsKey } from '../utils/pins'

const json = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })

const COLLECTIONS = [
  {
    id: 'c1',
    name: 'Whale song',
    description: null,
    timezone: null,
    record_count: 3,
    deleted_at: null,
    scope: 'local',
    schemas: [],
  },
]
const VIEWS = [
  {
    id: 'v1',
    schema_id: 's1',
    schema_name: 'selection',
    name: 'Missing selection_table',
    columns: [],
    filter_tree: null,
    sort: [],
  },
]
const SCHEMAS = [
  {
    id: 's1',
    name: 'selection',
    label: null,
    description: null,
    parent_id: null,
    display_template: null,
    fields: [],
    deleted_at: null,
  },
]

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

function renderPalette(onClose = vi.fn()) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route
            path="*"
            element={
              <>
                <CommandPalette onClose={onClose} />
                <Where />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return onClose
}

let searches: string[]
beforeEach(() => {
  searches = []
  localStorage.clear()
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), 'http://x').pathname
      if (path === '/api/collections') return json(COLLECTIONS)
      if (path === '/api/schemas') return json(SCHEMAS)
      if (path === '/api/views') return json(VIEWS)
      if (path === '/api/records/search') {
        searches.push(new URL(String(input), 'http://x').search)
        return json([
          {
            id: 'r1',
            dataset_id: 'c1',
            schema_name: 'selection',
            parent_record_id: null,
            data: {},
            natural_name: 'Humpback unit 3',
            collection: 'Whale song',
          },
        ])
      }
      return json([])
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

describe('CommandPalette', () => {
  it('lists pinned things when nothing is typed', async () => {
    localStorage.setItem(
      pinsKey(),
      JSON.stringify([
        {
          key: 'collection:c1',
          kind: 'collection',
          label: 'Whale song',
          to: '/collections/c1',
        },
      ]),
    )
    renderPalette()
    expect(await screen.findByText('Pinned')).toBeInTheDocument()
    expect(screen.getByText('Whale song')).toBeInTheDocument()
  })

  it('finds a saved filter by typing, and opens it', async () => {
    const user = userEvent.setup()
    const onClose = renderPalette()
    await user.type(screen.getByRole('combobox'), 'missing table')
    await user.click(await screen.findByText('Missing selection_table'))
    expect(onClose).toHaveBeenCalled()
    expect(screen.getByTestId('where')).toHaveTextContent(
      '/schemas/s1/records?view=Missing%20selection_table',
    )
  })

  it('pins a result with its star without opening it', async () => {
    const user = userEvent.setup()
    renderPalette()
    await user.type(screen.getByRole('combobox'), 'whale')
    await user.click(
      await screen.findByRole('button', { name: 'Pin Whale song' }),
    )
    expect(
      parseTargets(localStorage.getItem(pinsKey())).map((p) => p.label),
    ).toEqual(['Whale song'])
    expect(screen.getByTestId('where')).toHaveTextContent('/')
    expect(
      screen.getByRole('button', { name: 'Unpin Whale song' }),
    ).toBeInTheDocument()
  })

  it('opens the highlighted result with Enter', async () => {
    const user = userEvent.setup()
    renderPalette()
    await user.type(screen.getByRole('combobox'), 'se')
    await screen.findByText('Missing selection_table')
    await user.keyboard('{Enter}')
    expect(screen.getByTestId('where').textContent).not.toBe('/')
  })

  it('says so when nothing matches', async () => {
    const user = userEvent.setup()
    renderPalette()
    await user.type(screen.getByRole('combobox'), 'zzzz')
    expect(await screen.findByText(/Nothing matches/)).toBeInTheDocument()
  })

  it('finds records with one request, showing which collection each is in', async () => {
    const user = userEvent.setup()
    renderPalette()
    await user.type(screen.getByRole('combobox'), 'humpback')
    expect(await screen.findByText('Humpback unit 3')).toBeInTheDocument()
    expect(screen.getByText('selection · Whale song')).toBeInTheDocument()
    expect(searches).toHaveLength(1)
    expect(searches[0]).toContain('q=humpback')
  })

  it('does not search records for a single character', async () => {
    const user = userEvent.setup()
    renderPalette()
    await user.type(screen.getByRole('combobox'), 'z')
    await screen.findByText(/Nothing matches/)
    expect(searches).toHaveLength(0)
  })
})
