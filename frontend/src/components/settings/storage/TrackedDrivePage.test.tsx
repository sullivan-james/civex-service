import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import TrackedDrivePage from './TrackedDrivePage'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

const drive = (over: Record<string, unknown> = {}) => ({
  key: 'tracked-usb',
  label: 'USB',
  path: '/media/usb',
  state: 'readonly',
  reason: '',
  fix: '',
  marker: true,
  folders: [{ path: 'survey', files: 3, bytes: 6000, changed: 1, missing: 0 }],
  files: 3,
  bytes: 6000,
  changed: 1,
  missing: 0,
  ...over,
})

let current: ReturnType<typeof drive>
let calls: { method: string; path: string; body?: unknown }[]

beforeEach(() => {
  calls = []
  current = drive()
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://x')
      const p = url.pathname
      const method = init?.method ?? 'GET'
      calls.push({
        method,
        path: p,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
      })
      const base = '/api/tracked-drives/tracked-usb'
      if (p === base) return json(current)
      if (p === `${base}/files`)
        return json([
          {
            path: 'survey/a.tif',
            sha256: 'ab',
            size: 2000,
            state: url.searchParams.get('state'),
          },
        ])
      if (p === `${base}/candidates`)
        return json([
          {
            path: '/media/usb2',
            label: 'usb2',
            folders_found: 1,
            marker: null,
          },
        ])
      if (
        p === `${base}/pick` ||
        p === `${base}/check` ||
        p === `${base}/untrack`
      )
        return json(
          { id: 'j1', kind: 'pick_drive', status: 'running', run_id: null },
          202,
        )
      if (p === `${base}/untrack/preview`)
        return json({
          folder: 'survey',
          files: 3,
          bytes: 6000,
          records_only_here: 3,
          records_removed: 0,
          done: false,
          examples: [],
        })
      if (p === `${base}/accept`)
        return json(
          { id: 'j1', kind: 'accept_changes', status: 'running', run_id: null },
          202,
        )
      if (p === '/api/file-imports/jobs/j1')
        return json({ id: 'j1', kind: 'pick_drive', status: 'running' })
      return json({})
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/settings/storage/tracked/tracked-usb']}>
        <Routes>
          <Route
            path="/settings/storage/tracked/:key"
            element={<TrackedDrivePage />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('a tracked drive’s page', () => {
  it('shows its folders and lets a changed file be used as it is now', async () => {
    renderIt()
    expect(await screen.findByText('Connected')).toBeInTheDocument()
    expect(screen.getByText('survey')).toBeInTheDocument()
    expect(screen.getByText('Changed (1)')).toBeInTheDocument()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Use as it is now' }),
    )
    // Records may switch content: asked first.
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', {
        name: 'Use as they are now',
      }),
    )
    expect(calls).toContainEqual({
      method: 'POST',
      path: '/api/tracked-drives/tracked-usb/accept',
      body: { paths: ['survey/a.tif'] },
    })
  })

  it('stops tracking a folder, keeping its records unless asked', async () => {
    renderIt()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Stop tracking…' }),
    )
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/stay on the drive/)).toBeInTheDocument()
    await within(dialog).findByText('Also remove 3 records')
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Stop tracking' }),
    )
    expect(calls).toContainEqual({
      method: 'POST',
      path: '/api/tracked-drives/tracked-usb/untrack',
      body: { folder: 'survey', remove_records: false },
    })
  })

  it('offers the connected drives to pick when its mark is gone', async () => {
    current = drive({ state: 'wrong_drive', reason: 'No marker.' })
    renderIt()
    expect(await screen.findByText('Drive not found')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Check now' })).toBeNull()
    await userEvent.click(
      await screen.findByRole('button', { name: 'This is the drive' }),
    )
    expect(calls).toContainEqual({
      method: 'POST',
      path: '/api/tracked-drives/tracked-usb/pick',
      body: { path: '/media/usb2' },
    })
  })
})
