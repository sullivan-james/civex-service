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
    log: ['Setup: pip install shelfmark', 'marked 2 books'],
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
  it('says the environment once, and a step in another image on its card', () => {
    show()
    expect(screen.getAllByText('Environment')).toHaveLength(1)
    const covers = screen.getByRole('region', { name: 'Step 2' })
    expect(within(covers).getByText('covers:1')).toBeInTheDocument()
    const save = screen.getByRole('region', { name: 'Step 3' })
    expect(within(save).getByText('Runs on the server.')).toBeInTheDocument()
  })

  it('shows what a step got and passed on to the next', async () => {
    show()
    expect(
      await screen.findByLabelText('Passed on', {}, { timeout: 3000 }),
    ).toHaveTextContent('shelves: 2 · Updates shelf on 2 books')
    const mark = screen.getByRole('region', { name: 'Step 1' })
    await userEvent.click(within(mark).getByText('What it got and gave'))
    expect(await within(mark).findByText('2 records:')).toBeInTheDocument()
    expect(within(mark).getByText(/B-01/)).toBeInTheDocument()
  })

  it('opens a setup command in the log', async () => {
    show()
    await userEvent.click(screen.getByText('Environment'))
    const shared = screen.getByLabelText('Environment', { selector: 'ol' })
    expect(within(shared).getByText(/exit 0/)).toBeInTheDocument()
    await userEvent.click(within(shared).getByRole('button', { name: 'Log' }))
    expect(screen.getByText('Setup: pip install shelfmark')).toBeInTheDocument()
  })
})
