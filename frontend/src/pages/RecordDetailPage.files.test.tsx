import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import { ToastProvider } from '../components/ui/ToastProvider'
import RecordDetailPage from './RecordDetailPage'
import { finishExport } from '../components/files/testSupport'

afterEach(() => vi.unstubAllGlobals())

const json = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })

const field = (name: string, type: string) => ({
  id: name,
  name,
  label: null,
  type,
  required: false,
  restrictions: {},
  default: null,
  position: null,
})
const schema = (
  id: string,
  parent: string | null,
  fields: [string, string][],
) => ({
  id,
  name: id,
  label: null,
  description: null,
  parent_id: parent,
  display_template: null,
  fields: fields.map(([n, t]) => field(n, t)),
  deleted_at: null,
})

// Encounter -> Recording -> Selection: the files are on the Selections.
const FILES_BELOW = [
  schema('encounter', null, [['site', 'string']]),
  schema('recording', 'encounter', [['rate', 'integer']]),
  schema('selection', 'recording', [['table', 'file']]),
]
const NO_FILES = [
  schema('encounter', null, [['site', 'string']]),
  schema('recording', 'encounter', [['rate', 'integer']]),
]

const record = (schemaName: string, id: string) => ({
  id,
  dataset_id: 'c1',
  schema_name: schemaName,
  parent_record_id: null,
  data: { site: 'Stellwagen' },
  natural_name: 'Encounter 7',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  deleted_at: null,
  reference_labels: null,
  ancestors: [],
})

function renderPage(
  schemas: unknown[],
  schemaName = 'encounter',
  presets: unknown[] = [],
) {
  const requests: { path: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://x').pathname
      requests.push({ path, body: JSON.parse(String(init?.body ?? '{}')) })
      if (path === '/api/records/e7') return json(record(schemaName, 'e7'))
      if (path === '/api/records/e7/sync')
        return json({
          state: 'synced',
          remote: 'https://example.org/a/b/data',
          synced_at: null,
          pending: 0,
          files: 0,
          files_waiting: 0,
        })
      if (path === '/api/collections/c1')
        return json({ id: 'c1', name: 'hb', timezone: null, scope: 'local' })
      if (path === '/api/schemas') return json(schemas)
      if (path === '/api/store/volumes') return json([])
      if (path.endsWith('/record-counts')) return json({})
      if (path === '/api/workflows' || path === '/api/jobs') return json([])
      if (path === '/api/file-access/definitions') return json(presets)
      if (path === '/api/file-access/export')
        return json({
          dest: '/p',
          location: 'project',
          linked: 2,
          copied: 0,
          unchanged: 0,
          removed: 0,
          missing: [],
          complete: true,
          opened: true,
        })
      return json({})
    }),
  )
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/records/e7']}>
          <Routes>
            <Route path="/records/:id" element={<RecordDetailPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
  return requests
}

describe('files on a record page', () => {
  it('says once where it stands with its server', async () => {
    renderPage([])
    await screen.findByText(/^Synced with/)
    expect(screen.getAllByTestId('record-sync')).toHaveLength(1)
  })

  it('offers an Encounter its files, though only its Selections hold any', async () => {
    renderPage(FILES_BELOW)

    expect(
      await screen.findByRole('button', { name: /^export$/i }),
    ).toBeTruthy()
  })

  it('opens every file under the record, named from the record', async () => {
    const requests = renderPage(FILES_BELOW)
    await userEvent.click(
      await screen.findByRole('button', { name: /^export$/i }),
    )

    await userEvent.click(screen.getByRole('menuitem', { name: /^export…/i }))
    await finishExport()

    const sent = await vi.waitFor(() => {
      const r = requests.find((q) => q.path === '/api/file-access/export')
      if (!r) throw new Error('not sent yet')
      return r
    })
    // The record, and everything beneath it, whatever schema: no `schema_name`.
    expect(sent.body).toMatchObject({
      within: 'e7',
      name: 'Encounter 7',
      mode: 'link',
    })
    expect(sent.body.schema_name).toBeUndefined()
  })

  it('offers the exports saved with this kind of record, and where to set more up', async () => {
    const requests = renderPage(FILES_BELOW, 'encounter', [
      {
        id: 'd1',
        schema_id: 'encounter',
        schema_name: 'encounter',
        name: 'Contours',
        holder: 'selection',
        fields: ['contour'],
        filter_tree: null,
        files_layout: 'flat',
        include_files: true,
        tables: [],
      },
    ])
    await userEvent.click(
      await screen.findByRole('button', { name: /^export$/i }),
    )

    expect(
      screen.getByRole('menuitem', {
        name: /contours.*contour of selection · all in one folder/i,
      }),
    ).toBeTruthy()
    expect(
      screen.getByRole('menuitem', { name: /set up exports/i }),
    ).toBeTruthy()
    await userEvent.click(screen.getByRole('menuitem', { name: /contours/i }))
    // Saved with how it is handed over, so it runs straight away.

    const sent = await vi.waitFor(() => {
      const r = requests.find((q) => q.path === '/api/file-access/export')
      if (!r) throw new Error('not sent yet')
      return r
    })
    // The export saved with Encounters, run on this Encounter.
    expect(sent.body).toMatchObject({
      export: 'encounter/Contours',
      within: 'e7',
      name: 'Encounter 7-Contours',
    })
  })

  it('stays out of the way where nothing beneath can hold a file', async () => {
    renderPage(NO_FILES)

    // The page has loaded once the record's own heading is there.
    await screen.findByRole('heading', { name: /encounter 7/i })

    expect(screen.queryByRole('button', { name: /^export$/i })).toBeNull()
  })
})

describe('what a record contains', () => {
  it('is under its fields, not a tab of its own', async () => {
    renderPage(FILES_BELOW)
    const inside = await screen.findByRole('region', {
      name: 'Contains',
    })
    // The page says what kind of thing this is, above its name.
    expect(screen.getByRole('link', { name: 'Encounter' })).toBeInTheDocument()
    expect(inside).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: /Contains/ })).toBeNull()
    // The fields are on the same screen, above it.
    expect(screen.getByText('Stellwagen')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'History' })).toBeInTheDocument()
  })
})

describe('a record with many fields and things inside it', () => {
  const MANY = [
    schema(
      'encounter',
      null,
      Array.from(
        { length: 10 },
        (_, i) => [`f${i}`, 'string'] as [string, string],
      ),
    ),
    schema('recording', 'encounter', [['rate', 'integer']]),
  ]

  it('shows its first fields, the rest a click away, and no list of kinds beside it', async () => {
    renderPage(MANY)
    await screen.findByRole('region', { name: 'Contains' })
    expect(screen.getByText('F0')).toBeInTheDocument()
    expect(screen.queryByText('F9')).toBeNull()
    await userEvent.click(
      screen.getByRole('button', { name: 'Show all 10 fields' }),
    )
    expect(screen.getByText('F9')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show fewer' }))
    expect(screen.queryByText('F9')).toBeNull()
    // What is inside is said by the page itself.
    expect(screen.queryByRole('button', { name: 'All kinds' })).toBeNull()
  })
})

describe('the panels of a record with things inside', () => {
  it('hides a panel into a one-line dock and the rest take its room; charts start folded', async () => {
    localStorage.clear()
    renderPage(FILES_BELOW)
    await screen.findByRole('region', { name: 'Contains' })
    // The charts start folded away: what is inside matters more.
    expect(screen.queryByRole('region', { name: 'Charts' })).toBeNull()
    expect(
      screen.getByRole('button', { name: 'Show Charts' }),
    ).toBeInTheDocument()
    const fields = screen.getByRole('region', { name: 'Fields' })
    await userEvent.click(within(fields).getByRole('button', { name: 'Hide' }))
    // No big empty panel is left: a line in the dock, with a way back.
    expect(screen.queryByRole('region', { name: 'Fields' })).toBeNull()
    expect(screen.queryByText('Stellwagen')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Show Fields' }))
    expect(screen.getByText('Stellwagen')).toBeInTheDocument()
  })
})
