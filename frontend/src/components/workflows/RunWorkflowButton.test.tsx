import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { Workflow } from '../../api/workflows'
import { ToastProvider } from '../ui/ToastProvider'
import { RunWorkflowButton } from './RunWorkflowButton'
import StartRunPage from '../../pages/StartRunPage'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

const RID = '3f2b8c1e-0000-4000-8000-123456789abc'

const wf = (name: string, over: Partial<Workflow> = {}): Workflow => ({
  name,
  enabled: true,
  description: null,
  steps: 1,
  filename: `${name}.yaml`,
  stem: name,
  record_schema: null,
  inputs: null,
  runs_on: [],
  ...over,
})

let calls: { method: string; path: string; body: unknown }[]
let runStatus: number
let runBody: unknown = { id: 'j1' }
let listed: Workflow[] = []

beforeEach(() => {
  calls = []
  runStatus = 200
  runBody = { id: 'j1' }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://x')
      calls.push({
        method: init?.method ?? 'GET',
        path: url.pathname,
        body:
          init?.body instanceof FormData
            ? 'form'
            : init?.body
              ? JSON.parse(String(init.body))
              : undefined,
      })
      if (url.pathname.endsWith('/workflows')) return json(listed)
      if (url.pathname.endsWith(`/records/${RID}`))
        return json({
          id: RID,
          dataset_id: null,
          schema_name: 'doc',
          data: {},
          natural_name: 'Scan 1',
          ancestors: [],
        })
      if (url.pathname.endsWith('/run'))
        return runStatus === 200
          ? json(runBody, 202)
          : json({ detail: 'The queue is full' }, runStatus)
      return json({})
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

function renderIt(workflows: Workflow[], onStarted = () => {}) {
  listed = workflows
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>
          <Routes>
            <Route
              path="/"
              element={
                <RunWorkflowButton
                  workflows={workflows}
                  recordId={RID}
                  onStarted={onStarted}
                />
              }
            />
            <Route path="/records/:id/run/:stem" element={<StartRunPage />} />
            <Route path="/records/:id" element={<p>the record</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const runs = () => calls.filter((c) => c.path.endsWith('/run'))

describe('RunWorkflowButton', () => {
  it('shows nothing when no workflow applies', () => {
    renderIt([])
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('is one visible button when there is one workflow, and runs it at once', async () => {
    const user = userEvent.setup()
    renderIt([wf('ingest')])

    await user.click(screen.getByRole('button', { name: 'Run ingest' }))

    await waitFor(() => expect(runs()).toHaveLength(1))
    expect(runs()[0]).toMatchObject({
      method: 'POST',
      path: '/api/workflows/ingest/run',
      body: { record_id: RID },
    })
    expect(await screen.findByText('Started ingest.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull() // no popup to click through
  })

  it('offers a way to see the run that was just started', async () => {
    const onStarted = vi.fn()
    const user = userEvent.setup()
    renderIt([wf('ingest')], onStarted)

    await user.click(screen.getByRole('button', { name: 'Run ingest' }))
    await user.click(await screen.findByRole('button', { name: 'View run' }))

    expect(onStarted).toHaveBeenCalled()
  })

  it('says "Run started" and links the host\'s page when the host makes the run', async () => {
    runBody = {
      id: 'r1',
      workflow: 'ingest',
      status: 'pending',
      url: 'https://host.example/runs/r1',
      record_count: 1,
    }
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    const onStarted = vi.fn()
    const user = userEvent.setup()
    renderIt([wf('ingest')], onStarted)

    await user.click(screen.getByRole('button', { name: 'Run ingest' }))
    expect(await screen.findByText('Run started.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'View run' }))

    expect(open).toHaveBeenCalledWith(
      'https://host.example/runs/r1',
      '_blank',
      'noopener',
    )
    expect(onStarted).not.toHaveBeenCalled()
    open.mockRestore()
  })

  it('lists several workflows under one button, on the page', async () => {
    const user = userEvent.setup()
    renderIt([wf('ingest'), wf('export')])

    await user.click(screen.getByRole('button', { name: /Run workflow/ }))
    await user.click(screen.getByRole('menuitem', { name: 'export' }))

    await waitFor(() => expect(runs()).toHaveLength(1))
    expect(runs()[0].path).toBe('/api/workflows/export/run')
  })

  it('says why when it could not be started', async () => {
    runStatus = 503
    const user = userEvent.setup()
    renderIt([wf('ingest')])

    await user.click(screen.getByRole('button', { name: 'Run ingest' }))

    expect(await screen.findByText(/Couldn't start ingest/)).toBeInTheDocument()
    expect(screen.getByText(/The queue is full/)).toBeInTheDocument()
  })

  it('asks for files on a page only when the workflow needs them, and never shows the record ID', async () => {
    const user = userEvent.setup()
    renderIt([
      wf('load', {
        inputs: { scans: { type: 'files', label: 'Scans' } } as never,
      }),
    ])

    await user.click(screen.getByRole('button', { name: 'Run load' }))

    const dialog = (await screen.findByText('Scans')).closest('form')!
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(within(dialog).getByText(/Drop files here or/)).toBeInTheDocument()
    expect(dialog).not.toHaveTextContent(RID)
    expect(dialog).not.toHaveTextContent(/Record ID/)
    expect(within(dialog).queryByRole('textbox')).toBeNull()
    expect(runs()).toHaveLength(0) // not run until the files are chosen and Run pressed

    await user.upload(
      within(dialog).getByLabelText('Scans: choose files'),
      new File(['x'], 'a.png'),
    )
    expect(within(dialog).getByText('a.png')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Run' }))

    await waitFor(() => expect(runs()).toHaveLength(1))
    expect(runs()[0].body).toBe('form') // the files go with the run
    expect(await screen.findByText('Started load.')).toBeInTheDocument()
    // back to the page the run was asked from, not a Runs tab
    expect(
      await screen.findByRole('button', { name: 'Run load' }),
    ).toBeInTheDocument()
  })

  it('asks for the values it takes, filled in with their defaults', async () => {
    const user = userEvent.setup()
    renderIt([
      wf('grade', {
        inputs: {
          cutoff: { type: 'value', label: 'Cutoff', default: 40 },
          note: { type: 'value', label: 'Note', default: null },
        } as never,
      }),
    ])

    await user.click(screen.getByRole('button', { name: 'Run grade' }))
    const dialog = (await screen.findByText('Cutoff')).closest('form')!
    const cutoff = within(dialog).getByRole('textbox', { name: 'Cutoff' })
    expect(cutoff).toHaveValue('40')
    await user.clear(cutoff)
    await user.type(cutoff, '55')
    await user.click(screen.getByRole('button', { name: 'Run' }))

    await waitFor(() => expect(runs()).toHaveLength(1))
    // A number where the default is one; a blank one is left to its default.
    expect(runs()[0].body).toEqual({ record_id: RID, values: { cutoff: 55 } })
  })
})
