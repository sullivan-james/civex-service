import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RunSteps from './RunSteps'
import type { RunStepDetail } from '../../api/workflows'

const json = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })

const built = (image: string) => ({
  image,
  digest: null,
  setup: [{ command: 'pip install shelfmark', seconds: 3, exit_code: 0 }],
  packages: [],
  packages_more: 0,
})

const step = (id: string, extra: Record<string, unknown>) =>
  ({
    step_id: id,
    status: 'success',
    duration_seconds: 1,
    got: [],
    gave: [],
    ...extra,
  }) as unknown as RunStepDetail

// A library's run: mark shelves, read covers in another image, save.
const steps = [
  step('mark', {
    plugin: 'civex.step',
    built: built('python:3.12'),
    setup_log: ['Collecting shelfmark'],
    notes: ['cache restored'],
    log: ['marked 2 books'],
  }),
  step('covers', { plugin: 'civex.step', built: built('covers:1') }),
  step('apply', { plugin: 'civex.apply@1' }),
]

const flow = {
  step_id: 'mark',
  plugin: 'civex.step',
  status: 'success',
  duration_seconds: 1,
  inputs: {
    'civex:given': {
      count: 2,
      records: [
        { id: 'b1', name: 'Book 01', schema: 'book', fields: {} },
        { id: 'b2', name: 'Book 02', schema: 'book', fields: {} },
      ],
    },
  },
  outputs: {
    shelves: 2,
    updates: {
      records: 2,
      kinds: [
        {
          kind: 'book',
          created: 0,
          updated: 2,
          deleted: 0,
          files: 0,
          fields: ['shelf'],
          rows: [
            {
              record: 'b1',
              name: 'Book 01',
              op: 'update',
              values: { shelf: { old: null, new: 'B-01' } },
            },
          ],
        },
      ],
    },
  },
  job_id: 'j1',
  record_id: null,
  clipped: false,
}

function show() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/steps/mark')) return json(flow)
      if (url.includes('/steps/')) return new Response('{}', { status: 404 })
      if (url.includes('/records/')) return json({ id: 'b1', name: 'Book 01' })
      return json([])
    }),
  )
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter>
        <RunSteps steps={steps} runId="run-1" />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('RunSteps', () => {
  it('sets up once, before the steps, then runs and saves', () => {
    show()
    const stages = screen.getAllByRole('heading', { level: 3 })
    expect(stages.map((h) => h.textContent)).toEqual([
      'Setting up',
      'Running',
      'Save changes',
    ])
    expect(screen.getAllByText('Environment')).toHaveLength(1)
    // Save to record is the last stage, not a numbered step.
    expect(screen.queryByRole('region', { name: 'Step 3' })).toBeNull()
    expect(
      screen.getByRole('region', { name: 'Save to record' }),
    ).toBeInTheDocument()
  })

  it('keeps setup and runner notes out of a step’s own log', async () => {
    show()
    const mark = screen.getByRole('region', { name: 'Step 1' })
    await userEvent.click(within(mark).getByRole('button', { name: /Mark/ }))
    await userEvent.click(within(mark).getByText('Log'))
    expect(within(mark).getByText('marked 2 books')).toBeInTheDocument()
    expect(within(mark).queryByText('Collecting shelfmark')).toBeNull()
    expect(within(mark).queryByText('cache restored')).toBeNull()

    const setup = screen.getByRole('region', { name: 'Setting up' })
    await userEvent.click(within(setup).getByText('Environment'))
    expect(within(setup).getByText('cache restored')).toBeInTheDocument()
    expect(within(setup).getAllByText(/exit 0/)).toHaveLength(2)
    expect(
      within(setup).getByRole('region', {
        name: 'Step 2 (Covers) environment',
      }),
    ).toHaveTextContent('covers:1')
    await userEvent.click(
      within(setup).getAllByRole('button', { name: 'Log' })[0],
    )
    expect(within(setup).getByText('Collecting shelfmark')).toBeInTheDocument()
  })

  it('opens a step to what it got and gave, and says what it passed on', async () => {
    show()
    const mark = screen.getByRole('region', { name: 'Step 1' })
    await userEvent.click(within(mark).getByRole('button', { name: /Mark/ }))
    expect(await within(mark).findByText('2 records:')).toBeInTheDocument()
    expect(within(mark).getByText(/B-01/)).toBeInTheDocument()
    expect(screen.getAllByLabelText('Passed on')[0]).toHaveTextContent(
      'Passed shelves: 2 · Updates shelf on 2 books to Covers',
    )
  })

  it('shows a local run’s environment under Setting up', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json([])),
    )
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <RunSteps
            steps={[
              step('mark', {
                plugin: 'civex.step',
                environment: { where: 'this machine', python: '3.12' },
              }),
            ]}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    const setup = screen.getByRole('region', { name: 'Setting up' })
    await userEvent.click(within(setup).getByText('Environment'))
    expect(within(setup).getByText('this machine')).toBeInTheDocument()
    expect(within(setup).getByText('3.12')).toBeInTheDocument()
  })
})
