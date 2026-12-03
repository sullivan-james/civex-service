import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import { ToastProvider } from '../components/ui'
import { ThemeProvider } from '../hooks/useTheme'
import { fakeServer } from '../components/files/testSupport'
import {
  emptyDraft,
  readDraft,
  writeDraft,
  type WorkflowDraft,
} from '../utils/workflowModel'
import WorkflowPage from './WorkflowPage'

afterEach(() => vi.unstubAllGlobals())
beforeAll(() => {
  window.matchMedia ??= ((query: string) => ({
    matches: false,
    media: query,
    addEventListener() {},
    removeEventListener() {},
  })) as unknown as typeof window.matchMedia
})

const nightly = (over: Partial<WorkflowDraft> = {}) =>
  writeDraft('', {
    ...emptyDraft(),
    name: 'Tidy',
    schema: 'job',
    enabled: true,
    schedule: { cron: '0 3 * * *', records: false, where: null, limit: null },
    ...over,
  })

/** The workflow page of `tidy`, whose saved text is `content`; the server
 * rewrites `enabled` on PATCH as civex does. */
function open(content: string, url = '/workflows/tidy') {
  let saved = content
  // Every write is a new library version; a save from an older one is a 409.
  let version = 1
  const detail = () => ({
    stem: 'tidy',
    name: 'Tidy',
    content: saved,
    version,
    enabled: readDraft(saved).ok,
  })
  const calls = fakeServer({
    // Before '/api/workflows', which would otherwise answer its sub-paths.
    '/api/workflows/secrets': (_b: Record<string, unknown>, method: string) =>
      method === 'GET'
        ? new Response(
            JSON.stringify({
              secrets: [
                { name: 'OLD_KEY', updated_at: new Date().toISOString() },
              ],
            }),
            { headers: { 'Content-Type': 'application/json' } },
          )
        : new Response(null, { status: 204 }),
    '/api/workflows': [
      {
        name: 'Tidy',
        description: null,
        steps: 0,
        filename: 'tidy.yaml',
        stem: 'tidy',
        record_schema: null,
        inputs: null,
        runs_on: ['schedule'],
        enabled: true,
      },
    ],
    '/api/workflows/tidy': (body: Record<string, unknown>, method: string) => {
      if (method === 'PUT' && body.base_version !== version)
        return new Response(JSON.stringify({ detail: 'Changed meanwhile.' }), {
          status: 409,
          headers: { 'Content-Type': 'application/json' },
        })
      if (method === 'PATCH' || method === 'PUT') version += 1
      if (method === 'PATCH') {
        const r = readDraft(saved)
        if (r.ok)
          saved = writeDraft(saved, {
            ...r.draft,
            enabled: body.enabled as boolean,
          })
      }
      if (method === 'PUT') saved = body.content as string
      return new Response(JSON.stringify(detail()), {
        headers: { 'Content-Type': 'application/json' },
      })
    },
    '/api/steps': [],
    '/api/schemas': [],
    '/api/collections': [],
    '/api/remote': { serving: false, remote: null },
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <ToastProvider>
          <MemoryRouter initialEntries={[url]}>
            <Routes>
              <Route path="/workflows/:stem/*" element={<WorkflowPage />} />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  )
  return {
    calls,
    saved: () => readDraft(saved),
  }
}

const settingsTab = () => screen.findByRole('tab', { name: /^Settings/ })

describe('the Settings tab', () => {
  it('lists its pages beside each other and holds what moved from the steps', async () => {
    const user = userEvent.setup()
    open(nightly())
    await user.click(await settingsTab())
    const pages = screen.getByRole('tablist', { name: 'Settings' })
    expect(
      within(pages)
        .getAllByRole('tab')
        .map((t) => t.textContent),
    ).toEqual(['General', 'Access', 'Internet', 'Secrets', 'On a computer'])
    expect(screen.getByRole('textbox', { name: /Name/ })).toHaveValue('Tidy')

    await user.click(within(pages).getByRole('tab', { name: 'Access' }))
    expect(screen.getByText('Changes what its steps say')).toBeInTheDocument()
    expect(
      screen.getByRole('checkbox', { name: 'Ask before saving' }),
    ).toBeInTheDocument()
    await user.click(within(pages).getByRole('tab', { name: 'Internet' }))
    expect(
      screen.getByRole('radiogroup', { name: 'While steps run' }),
    ).toBeInTheDocument()
    await user.click(within(pages).getByRole('tab', { name: 'Secrets' }))
    expect(
      screen.getByRole('textbox', { name: 'Secret name' }),
    ).toBeInTheDocument()
    await user.click(within(pages).getByRole('tab', { name: 'On a computer' }))
    expect(
      screen.getByRole('radiogroup', { name: 'This computer' }),
    ).toBeInTheDocument()
  })

  it('has a Resources page only while it sets up on the hub', async () => {
    const user = userEvent.setup()
    open(
      nightly({
        setup: {
          hub: { image: 'python:3.12-slim', commands: [] },
          computer: { commands: [] },
        },
      }),
    )
    await user.click(await settingsTab())
    await user.click(screen.getByRole('tab', { name: 'Resources' }))
    expect(screen.getByLabelText('CPU cores')).toBeInTheDocument()
    expect(screen.getByLabelText('Minutes')).toBeInTheDocument()
  })

  it('counts what is to fix on the tab and on the page', async () => {
    open(nightly({ name: '' }), '/workflows/tidy?tab=settings')
    expect(await settingsTab()).toHaveAccessibleName('Settings: 1 to fix')
    expect(
      screen.getByRole('tab', { name: 'General: 1 to fix' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Give it a name.')).toBeInTheDocument()
  })

  it('saves changes made on both tabs with one Save', async () => {
    const user = userEvent.setup()
    const server = open(nightly())
    await user.click(await settingsTab())
    const name = screen.getByRole('textbox', { name: /Name/ })
    await user.clear(name)
    await user.type(name, 'Tidy up')
    await user.click(screen.getByRole('tab', { name: 'Internet' }))
    await user.click(screen.getByRole('radio', { name: 'Any site' }))
    await user.click(screen.getByRole('tab', { name: 'Steps' }))
    expect(screen.getByRole('button', { name: 'Discard' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(server.calls.filter((c) => c.method === 'PUT').length).toBe(1),
    )
    const r = server.saved()
    expect(r.ok && r.draft.name).toBe('Tidy up')
    expect(r.ok && r.draft.permissions.network).toEqual({
      setup: [],
      steps: 'any',
    })
  })
})

describe('the Internet page', () => {
  it('adds sites for setup and for the steps', async () => {
    const user = userEvent.setup()
    const server = open(nightly())
    await user.click(await settingsTab())
    await user.click(screen.getByRole('tab', { name: 'Internet' }))
    await user.type(
      screen.getByRole('textbox', {
        name: 'Add a site: Sites while setting up',
      }),
      'https://Files.example.com/{Enter}',
    )
    await user.click(screen.getByRole('radio', { name: 'Only these sites' }))
    const steps = screen.getByRole('textbox', {
      name: 'Add a site: Sites while steps run',
    })
    await user.type(steps, 'example.com/api{Enter}')
    expect(screen.getByText(/A site's name only/)).toBeInTheDocument()
    await user.clear(steps)
    await user.type(steps, 'api.example.com{Enter}')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(server.calls.filter((c) => c.method === 'PUT').length).toBe(1),
    )
    const r = server.saved()
    expect(r.ok && r.draft.permissions.network).toEqual({
      setup: ['files.example.com'],
      steps: ['api.example.com'],
    })
  })
})

describe('the on/off switch', () => {
  it('stays beside Save while there are changes, and the Save keeps it', async () => {
    const user = userEvent.setup()
    const server = open(nightly())
    await user.click(await settingsTab())
    await user.type(screen.getByRole('textbox', { name: /What it/ }), 'Nightly')
    expect(screen.getByRole('button', { name: 'Save' })).toBeInTheDocument()
    // Turning it off doesn't wait for the edit to be finished.
    await user.click(screen.getByRole('button', { name: 'On · Turn off' }))
    await screen.findByRole('button', { name: 'Off · Turn on' })
    expect(server.calls.some((c) => c.method === 'PATCH')).toBe(true)
    expect(
      screen.getByRole('checkbox', { name: 'Starts by itself' }),
    ).not.toBeChecked()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(server.calls.some((c) => c.method === 'PUT')).toBe(true),
    )
    const r = server.saved()
    expect(r.ok && r.draft.enabled).toBe(false)
    expect(r.ok && r.draft.description).toBe('Nightly')
  })

  it('is not put back by a Save after it was used with nothing changed', async () => {
    const user = userEvent.setup()
    const server = open(nightly())
    await user.click(
      await screen.findByRole('button', { name: 'On · Turn off' }),
    )
    await screen.findByRole('button', { name: 'Off · Turn on' })
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull()
    await user.click(await settingsTab())
    await user.type(screen.getByRole('textbox', { name: /What it/ }), 'x')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(server.calls.some((c) => c.method === 'PUT')).toBe(true),
    )
    const r = server.saved()
    expect(r.ok && r.draft.enabled).toBe(false)
  })

  it('stays in the text view too', async () => {
    const user = userEvent.setup()
    open(nightly())
    await user.click(
      await screen.findByRole('button', { name: 'More actions' }),
    )
    await user.click(screen.getByRole('menuitem', { name: 'See as text' }))
    expect(
      screen.getByRole('button', { name: 'On · Turn off' }),
    ).toBeInTheDocument()
  })
})

describe('the Secrets page', () => {
  it('offers a name a step uses, and sets its value with it', async () => {
    const user = userEvent.setup()
    const server = open(
      nightly({
        steps: [
          {
            id: 'fetch',
            plugin: '',
            config: {},
            inputs: {},
            condition: '',
            run: { command: 'curl -H "Key: $API_KEY" $HOME/x', files: [] },
          },
        ],
        permissions: { ...emptyDraft().permissions, secrets: ['OLD_KEY'] },
      }),
    )
    await user.click(await settingsTab())
    await user.click(screen.getByRole('tab', { name: 'Secrets' }))
    const old = await screen.findByRole('listitem', { name: 'OLD_KEY' })
    expect(within(old).getByText(/^Set /)).toBeInTheDocument()
    expect(screen.queryByText('$HOME')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add it' }))
    const row = screen.getByRole('listitem', { name: 'API_KEY' })
    expect(within(row).getByText('Not set')).toBeInTheDocument()
    expect(within(row).getByText('Used by Fetch')).toBeInTheDocument()
    await user.type(within(row).getByLabelText('Value of API_KEY'), 's3cret')
    await user.click(within(row).getByRole('button', { name: 'Set' }))
    await waitFor(() =>
      expect(
        server.calls.find(
          (c) =>
            c.method === 'PUT' && c.path === '/api/workflows/secrets/API_KEY',
        )?.body,
      ).toEqual({ value: 's3cret' }),
    )
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      const r = server.saved()
      expect(r.ok && r.draft.permissions.secrets).toEqual([
        'OLD_KEY',
        'API_KEY',
      ])
    })
  })
})
