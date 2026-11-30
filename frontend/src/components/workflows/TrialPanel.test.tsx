import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import type { TrialOnRecord, TrialResult } from '../../api/workflows'
import { TrialPanel } from './TrialPanel'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

const ok = (after: string): TrialResult => ({
  ok: true,
  steps: [],
  changes: [
    {
      record_id: 'r1',
      schema_name: 'rec',
      name: 'Dive 7',
      action: 'updated',
      fields: [
        {
          field: 'title',
          label: 'Title',
          dtype: 'string',
          before: 'old',
          after,
        },
      ],
    },
  ],
  would_start: {},
  error: null,
  log: null,
})

let answer: (body: { content: string }) => {
  body: unknown
  status?: number
}
let sent: { content: string; record_ids: string[] }[]
let hostFeatures: string[]
let startedTrial: (body: { content: string }) => unknown
let polled: (n: number) => unknown
let polls: number
let cancelled: string[]

beforeEach(() => {
  sent = []
  hostFeatures = ['local_workflows']
  polls = 0
  cancelled = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://x')
      if (url.pathname.endsWith('/workflows/try-many')) {
        const body = JSON.parse(String(init?.body))
        sent.push(body)
        const a = answer(body)
        return json(a.body, a.status ?? 200)
      }
      if (url.pathname.endsWith('/status/features'))
        return json({ features: hostFeatures, all: {} })
      if (
        url.pathname.endsWith('/workflows/trials') &&
        init?.method === 'POST'
      ) {
        const body = JSON.parse(String(init?.body))
        sent.push(body)
        return json(startedTrial(body), 202)
      }
      if (url.pathname.includes('/workflows/trials/')) {
        if (init?.method === 'DELETE') {
          cancelled.push(url.pathname)
          return new Response(null, { status: 204 })
        }
        polls += 1
        return json(polled(polls))
      }
      if (url.pathname.endsWith('/schemas'))
        return json([{ id: 's', name: 'rec', label: 'Recording', fields: [] }])
      return json([])
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

const trials = (...ts: TrialOnRecord[]) => ({ trials: ts, sampled: true })
const on = (record_id: string, result: TrialResult | null, problem = null) => ({
  record_id,
  name: record_id === 'r1' ? 'Dive 7' : 'Dive 8',
  result,
  problem,
})

function renderIt(props: Partial<Parameters<typeof TrialPanel>[0]> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (p: Partial<Parameters<typeof TrialPanel>[0]>) => (
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <TrialPanel
          content="name: x"
          schema="rec"
          inputs={{}}
          plugins={[]}
          {...props}
          {...p}
        />
      </MemoryRouter>
    </QueryClientProvider>
  )
  const r = render(view({}))
  return {
    unmount: () => r.unmount(),
    rerender: (p: Partial<Parameters<typeof TrialPanel>[0]>) =>
      r.rerender(view(p)),
  }
}

const press = async (name = 'Try') =>
  userEvent.click(await screen.findByRole('button', { name }))

describe('TrialPanel (Try)', () => {
  it('runs when Try is pressed, on the latest records, and says what each would get', async () => {
    answer = () => ({
      body: trials(on('r1', ok('new')), on('r2', ok('other'))),
    })
    renderIt()
    await new Promise((r) => setTimeout(r, 100))
    expect(sent).toEqual([])
    await press()
    expect(
      await screen.findByText(/Would change every one\./),
    ).toBeInTheDocument()
    expect(sent[0]).toEqual({ content: 'name: x', record_ids: [], sample: 5 })
    expect(screen.getByText('Dive 7')).toBeInTheDocument()
    expect(screen.getByText('new')).toBeInTheDocument()
    expect(
      screen.getByText(/On the Recording records changed last/),
    ).toBeInTheDocument()
  })

  it('waits to be told again when the workflow changes, then marks what changed', async () => {
    answer = ({ content }) => ({
      body: trials(
        on('r1', ok(content === 'name: x' ? 'new' : 'newer')),
        on('r2', ok('same')),
      ),
    })
    const { rerender } = renderIt()
    await press()
    await screen.findByText('new')
    rerender({ content: 'name: y' })
    expect(await screen.findByText(/edited it since/)).toBeInTheDocument()
    expect(sent).toHaveLength(1)
    await press('Try again')
    expect(await screen.findByText('newer')).toBeInTheDocument()
    const badges = screen.getAllByText('Changed')
    expect(badges).toHaveLength(1)
    expect(sent.map((b) => b.content)).toEqual(['name: x', 'name: y'])
  })

  it('says where it fails', async () => {
    answer = () => ({
      body: trials(
        on('r1', {
          ok: false,
          steps: [
            {
              step_id: 'read',
              plugin: 'p',
              status: 'failed',
              inputs: {},
              outputs: null,
              duration_seconds: 0,
              error: 'boom',
              depends_on: [],
            },
          ],
          changes: [],
          would_start: {},
          error: {
            kind: 'not_found',
            message: "Field 'x' not found",
            retryable: false,
            step: 'read',
          },
          log: null,
        }),
      ),
    })
    renderIt()
    await press()
    expect(
      await screen.findByText(/Step 1 fails: Field 'x' not found/),
    ).toBeInTheDocument()
    expect(screen.getByText(/Fails on 1 of 1/)).toBeInTheDocument()
  })

  it('lists what the server says is wrong with the workflow', async () => {
    answer = () => ({
      status: 422,
      body: { detail: [{ step: 'read', message: "Unknown plugin 'nope'" }] },
    })
    const onInvalid = vi.fn()
    renderIt({ onInvalid })
    await press()
    await waitFor(() =>
      expect(screen.getByText(/Unknown plugin 'nope'/)).toBeInTheDocument(),
    )
    expect(onInvalid).toHaveBeenCalledTimes(1)
  })

  it('waits while there is something left to choose', async () => {
    answer = () => ({ body: trials() })
    renderIt({ ready: false, waiting: 'Choose 2 more things.' })
    expect(screen.getByText('Choose 2 more things.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try' })).toBeDisabled()
    expect(sent).toEqual([])
  })

  it('shows the context values and lookup files a program step is given', async () => {
    const result: TrialResult = {
      ...ok('x'),
      steps: [
        {
          step_id: 'calibrate',
          plugin: 'run',
          status: 'success',
          inputs: {},
          outputs: {
            resolved: {
              r1: {
                context: { site: 'north' },
                lookup: { cal: 'in/lookup/cal/ab12/calibration.csv' },
              },
              r2: {
                context: { site: 'south' },
                skipped: 'no cal record where site = south',
              },
            },
          },
          duration_seconds: 0,
          error: null,
          depends_on: [],
        },
      ],
    }
    answer = () => ({ body: trials(on('r1', result)) })
    renderIt()
    await press()
    expect(await screen.findByText(/site: north/)).toBeTruthy()
    expect(screen.getByText(/cal: calibration\.csv/)).toBeTruthy()
    expect(
      screen.getByText(/Left out: no cal record where site = south/),
    ).toBeTruthy()
  })
})

const PNG =
  'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='

const step = (
  step_id: string,
  outputs: Record<string, unknown> | null,
  status: 'success' | 'failed' = 'success',
) => ({
  step_id,
  plugin: 'run',
  status,
  inputs: {},
  outputs,
  duration_seconds: 2,
  error: null,
  depends_on: [],
})

describe('TrialPanel: what a trial would do beyond the values', () => {
  const press1 = async () => {
    renderIt()
    await press()
  }

  it('lists files it would add or replace, with a preview of small ones', async () => {
    const result: TrialResult = {
      ...ok('x'),
      changes: [
        {
          record_id: 'r1',
          schema_name: 'rec',
          name: 'Dive 7',
          action: 'updated',
          fields: [
            {
              field: 'summary',
              label: 'Summary',
              dtype: 'file',
              before: { sha256: 'aa', filename: 'old.csv', size: 10 },
              after: { sha256: 'bb', filename: 'stats.csv', size: 2048 },
            },
            {
              field: 'plot',
              label: 'Plot',
              dtype: 'file',
              before: null,
              after: { sha256: 'cc', filename: 'plot.png', size: 90 },
            },
            {
              field: 'title',
              label: 'Title',
              dtype: 'string',
              before: 'a',
              after: 'b',
            },
          ],
          previews: {
            bb: { kind: 'text', text: 'col1,col2\n1,2' },
            cc: { kind: 'image', data_url: PNG },
          },
        },
      ],
    }
    answer = () => ({ body: trials(on('r1', result)) })
    await press1()
    const files = await screen.findByRole('list', { name: 'Files' })
    expect(files.textContent).toContain('Would replace')
    expect(files.textContent).toContain('stats.csv')
    expect(files.textContent).toContain('Table · 2.0 KB')
    expect(files.textContent).toContain('Now: old.csv')
    expect(files.textContent).toContain('Would be added')
    expect(files.textContent).toContain('Image · 90 B')
    expect(screen.getByLabelText('stats.csv preview').textContent).toContain(
      'col1,col2',
    )
    expect(screen.getByAltText('plot.png preview')).toBeInTheDocument()
    expect(
      screen.getByText(/It would change 1 record and store 2 files/),
    ).toBeTruthy()
  })

  it('never shows an image preview that is not a raster data URL', async () => {
    const result: TrialResult = {
      ...ok('x'),
      changes: [
        {
          record_id: 'r1',
          schema_name: 'rec',
          name: 'Dive 7',
          action: 'updated',
          fields: [
            {
              field: 'p',
              label: 'P',
              dtype: 'file',
              before: null,
              after: { sha256: 'cc', filename: 'p.png', size: 9 },
            },
          ],
          previews: {
            cc: { kind: 'image', data_url: 'https://evil.example/x.png' },
          },
        },
      ],
    }
    answer = () => ({ body: trials(on('r1', result)) })
    await press1()
    await screen.findByRole('list', { name: 'Files' })
    expect(screen.queryByAltText('p.png preview')).toBeNull()
  })

  it('says a record was left out because its file is not on the host yet', async () => {
    const result: TrialResult = {
      ...ok('x'),
      changes: [],
      steps: [
        step('go', {
          warnings: [
            {
              level: 'warn',
              message: 'skipped: dive7.wav is not on the host yet',
              record: 'r1',
            },
          ],
        }),
      ],
    }
    answer = () => ({ body: trials(on('r1', result)) })
    await press1()
    expect(
      await screen.findByText('Not on the host yet: dive7.wav'),
    ).toBeInTheDocument()
    expect(screen.queryByText('Changes nothing')).toBeNull()
    expect(screen.getByText('Not on the host yet')).toBeInTheDocument()
  })

  it('shows civex warn and civex fail notes, the step logs and what it ran in', async () => {
    const result: TrialResult = {
      ...ok('x'),
      steps: [
        step('go', {
          log: ['installing', 'done'],
          environment: { where: 'the host', image: 'python:3.12' },
          notes: ['cache restored'],
          warnings: [
            { level: 'warn', message: 'sweep 3 looks short', record: 'r1' },
            { level: 'fail', message: 'no contour', record: null },
          ],
        }),
      ],
    }
    answer = () => ({ body: trials(on('r1', result)) })
    await press1()
    const warnings = await screen.findByLabelText('Warnings')
    expect(warnings.textContent).toContain('sweep 3 looks short')
    expect(warnings.textContent).toContain('no contour')
    expect(screen.getByText(/1 warning|2 warnings/)).toBeTruthy()
    await userEvent.click(screen.getByText('Output'))
    await userEvent.click(screen.getByText('go'))
    expect((await screen.findByLabelText('go output')).textContent).toBe(
      'installing\ndone',
    )
    expect(screen.getByText('cache restored')).toBeInTheDocument()
    expect(screen.getByText('Environment')).toBeInTheDocument()
  })

  it('says how many records and values were left out, and shows all it has', async () => {
    const fields = Array.from({ length: 12 }, (_, i) => ({
      field: `f${i}`,
      label: `Field ${i}`,
      dtype: 'string',
      before: null,
      after: `v${i}`,
      clipped: i === 0,
    }))
    const result: TrialResult = {
      ...ok('x'),
      changes: [
        {
          record_id: 'r1',
          schema_name: 'rec',
          name: 'Dive 7',
          action: 'updated',
          fields,
          more_fields: 40,
        },
      ],
      more_changes: 7,
    }
    answer = () => ({ body: trials(on('r1', result)) })
    await press1()
    expect(await screen.findByText('Field 9')).toBeInTheDocument()
    expect(screen.queryByText('Field 10')).toBeNull()
    expect(screen.getByText(/cut short/)).toBeInTheDocument()
    expect(
      screen.getByText(/It touched 7 more records; the first 1 are shown/),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show all 52' }))
    expect(screen.getByText('Field 11')).toBeInTheDocument()
    expect(screen.getByText(/40 more aren’t shown/)).toBeInTheDocument()
  })
})

describe('TrialPanel where a host runs the workflows', () => {
  beforeEach(() => {
    hostFeatures = ['hosted_runs', 'workflow_library', 'accounts']
  })

  it('asks the host for a trial and shows what it would do once it has run', async () => {
    startedTrial = () => ({
      id: 't1',
      workflow: 'x',
      status: 'pending',
      error: null,
      sampled: true,
      trials: [],
    })
    polled = (n) => ({
      id: 't1',
      workflow: 'x',
      status: n < 2 ? 'running' : 'completed',
      error: null,
      sampled: false,
      trials: n < 2 ? [] : [on('r1', ok('from the runner'))],
    })
    renderIt()
    await press()
    expect(
      (await screen.findAllByText('from the runner', {}, { timeout: 5000 }))
        .length,
    ).toBeGreaterThan(0)
    expect(sent).toEqual([{ content: 'name: x', record_ids: [], sample: 5 }])
    expect(polls).toBeGreaterThanOrEqual(2)
    expect(screen.getByText(/Would change every one\./)).toBeInTheDocument()
  })

  it('shows records it could not try beside the ones it did', async () => {
    startedTrial = () => ({
      id: 't1',
      workflow: 'x',
      status: 'pending',
      error: null,
      sampled: false,
      trials: [on('r2', null, 'That record is deleted.' as never)],
    })
    polled = () => ({
      id: 't1',
      workflow: 'x',
      status: 'completed',
      error: null,
      sampled: false,
      trials: [on('r1', ok('done'))],
    })
    renderIt()
    await press()
    expect(await screen.findByText('done')).toBeInTheDocument()
    expect(screen.getByText('Dive 8')).toBeInTheDocument()
  })

  it('says why the whole trial failed', async () => {
    startedTrial = () => ({
      id: 't1',
      workflow: 'x',
      status: 'pending',
      error: null,
      sampled: false,
      trials: [],
    })
    polled = () => ({
      id: 't1',
      workflow: 'x',
      status: 'failed',
      error: 'No runner is free right now.',
      sampled: false,
      trials: [],
    })
    renderIt()
    await press()
    expect(
      await screen.findByText('No runner is free right now.'),
    ).toBeInTheDocument()
  })

  it('shows what a failed step printed', async () => {
    startedTrial = () => ({
      id: 't1',
      workflow: 'x',
      status: 'pending',
      error: null,
      sampled: false,
      trials: [],
    })
    polled = () => ({
      id: 't1',
      workflow: 'x',
      status: 'completed',
      error: null,
      sampled: false,
      trials: [
        on('r1', {
          ...ok('unused'),
          ok: false,
          changes: [],
          error: {
            kind: 'plugin_error',
            message: "step 'go': the commands exited with 1",
            retryable: false,
            step: 'go',
          },
          log: '  [go] ERROR: Could not open requirements file\n  [go] ✗ the commands exited with 1\n',
        }),
      ],
    })
    renderIt()
    await press()
    expect((await screen.findByLabelText('Log')).textContent).toContain(
      '[go] ERROR: Could not open requirements file',
    )
  })

  it('stops the host trial when the editor is left', async () => {
    startedTrial = () => ({
      id: 't1',
      workflow: 'x',
      status: 'pending',
      error: null,
      sampled: false,
      trials: [],
    })
    polled = (n) => ({
      id: 't1',
      workflow: 'x',
      status: n < 99 ? 'running' : 'completed',
      error: null,
      sampled: false,
      trials: [],
    })
    const { unmount } = renderIt()
    await press()
    await waitFor(() => expect(polls).toBeGreaterThanOrEqual(1))
    unmount()
    await waitFor(
      () => expect(cancelled).toEqual(['/api/workflows/trials/t1']),
      {
        timeout: 5000,
      },
    )
    expect(sent.map((b) => b.content)).toEqual(['name: x'])
  })
})
