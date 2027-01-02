import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { screen, within } from '@testing-library/react'
import { QueryClient } from '@tanstack/react-query'
import { Route, Routes } from 'react-router'
import WorkflowPage from './WorkflowPage'
import { renderIn } from '../test/render'
import { json, onFetch } from '../test/server'

const version = (v: number, pins: Record<string, number>) => ({
  version: v,
  sha256: String(v).repeat(64),
  published_by: 'laptop',
  published_at: '2026-10-08T00:00:00Z',
  pins,
})

const shared = (name: string, over: Record<string, unknown> = {}) => ({
  kind: 'workflow',
  name,
  filename: `${name}.yaml`,
  sha256: '3'.repeat(64),
  size: 1,
  version: 3,
  title: name,
  description: 'Shared description',
  provides: null,
  needs: ['project.shared_step'],
  pins: { 'project.shared_step': 2 },
  triggers: [],
  published_by: 'laptop',
  published_at: null,
  history: [
    version(3, { 'project.shared_step': 2 }),
    version(2, { 'project.shared_step': 1 }),
    version(1, { 'project.shared_step': 1 }),
  ],
  here: 'older',
  local_version: 2,
  missing: [],
  content: 'name: from-elsewhere\nsteps: []\n',
  ...over,
})

beforeEach(() => {
  onFetch((url) => {
    if (url.pathname === '/api/workflows')
      return json([
        {
          name: 'tidy',
          description: null,
          steps: 1,
          filename: 'tidy.yaml',
          stem: 'tidy',
          record_schema: null,
          inputs: null,
          runs_on: ['record_created on encounter'],
        },
      ])
    if (url.pathname === '/api/remote')
      return json({ serving: false, remote: 'https://hub.test' })
    if (url.pathname === '/api/remote/library')
      return json([
        shared('tidy'),
        shared('from-elsewhere', { here: 'absent', local_version: null }),
        {
          ...shared('shared_step'),
          kind: 'plugin',
          provides: 'project.shared_step',
          version: 2,
          local_version: 1,
          here: 'older',
        },
      ])
    if (url.pathname === '/api/remote/library/workflow/from-elsewhere')
      return json(shared('from-elsewhere'))
    if (url.pathname === '/api/steps') return json([])
    if (url.pathname === '/api/workflows/tidy')
      return json({
        stem: 'tidy',
        name: 'Tidy',
        content: 'name: Tidy\nsteps: []\n',
        version: 1,
      })
    if (['/api/schemas', '/api/collections'].includes(url.pathname))
      return json([])
    return json({})
  })
})
afterEach(() => vi.unstubAllGlobals())

function renderAt(url: string) {
  return renderIn(
    <Routes>
      <Route path="/workflows/:stem" element={<WorkflowPage />} />
    </Routes>,
    { at: url },
  )
}

describe('WorkflowPage', () => {
  it('shows every version, which one is here, and what each uses', async () => {
    renderAt('/workflows/tidy?tab=settings')
    expect(await screen.findAllByText('v2 here · v3 available')).toHaveLength(2)
    const rows = (await screen.findAllByRole('row')).slice(1)
    const [v3, v2, v1] = rows
    expect(within(v3).getByRole('button', { name: 'Update…' })).toBeTruthy()
    expect(within(v2).getByText('Here')).toBeTruthy()
    expect(
      within(v2).queryByRole('button', { name: /Update|Roll back/ }),
    ).toBeNull()
    expect(within(v1).getByRole('button', { name: 'Roll back…' })).toBeTruthy()
    // (many records are run on from the records list, not from here)
    expect(screen.queryByText('Run on…')).toBeNull()
  })

  it('has a page for a workflow only in the library, to install it from', async () => {
    renderAt('/workflows/from-elsewhere')
    expect(await screen.findByText(/Not installed here/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Install…' })).toBeTruthy()
    expect(screen.queryByText('Run on…')).toBeNull()
  })
})

describe('a failed refresh', () => {
  it('keeps the page, with the reason above it', async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    renderIn(
      <Routes>
        <Route path="/workflows/:stem" element={<WorkflowPage />} />
      </Routes>,
      { at: '/workflows/tidy?tab=settings', client },
    )
    await screen.findAllByText('v2 here · v3 available')
    const others = vi.mocked(fetch).getMockImplementation()!
    vi.mocked(fetch).mockImplementation(async (input, init) =>
      new URL(String(input), 'http://x').pathname === '/api/workflows'
        ? json({ detail: 'The server is busy.' }, 500)
        : others(input, init),
    )
    await client.invalidateQueries({ queryKey: ['workflows'] })
    expect(await screen.findByText(/The server is busy/)).toBeTruthy()
    expect(screen.getAllByText('v2 here · v3 available')).toHaveLength(2)
  })
})
