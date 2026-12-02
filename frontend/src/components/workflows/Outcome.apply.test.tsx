import { describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Outcome } from './Outcome'
import type { TrialResult } from '../../api/workflows'

const result = (unapplied: boolean): TrialResult => ({
  ok: true,
  steps: [],
  changes: [
    {
      record_id: 'r1',
      schema_name: 'doc',
      name: 'A doc',
      action: 'updated',
      fields: [
        {
          field: 'title',
          label: 'Title',
          dtype: 'string',
          before: 't',
          after: 'new',
        },
      ],
    } as unknown as TrialResult['changes'][number],
  ],
  would_start: {},
  error: null,
  log: null,
  unapplied,
})

describe('what a test would change', () => {
  it('says it is not written until Save to record when none ran', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <Outcome result={result(true)} plugins={[]} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(
      screen.getByText('Not written until Save to record.'),
    ).toBeInTheDocument()
  })
  it('says nothing more once an Apply ran', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <Outcome result={result(false)} plugins={[]} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.queryByText('Not written until Save to record.')).toBeNull()
  })
})

describe('a trial’s steps', () => {
  it('shows them as a run’s: set up once, each step on its own', async () => {
    const { default: userEvent } = await import('@testing-library/user-event')
    const trial: TrialResult = {
      ...result(true),
      steps: [
        {
          step_id: 'mark',
          plugin: 'civex.step',
          status: 'success',
          inputs: {
            prefix: 'B-',
            'civex:given': {
              count: 1,
              records: [{ id: 'b1', name: 'Book 01', fields: { title: 'A' } }],
            },
          },
          outputs: {
            shelf: 'B-01',
            log: ['marked'],
            notes: ['sandbox reused'],
            setup_log: ['Collecting shelfmark'],
          },
          duration_seconds: 1,
          error: null,
          depends_on: [],
          built: {
            image: 'python:3.12',
            setup: [{ command: 'pip install shelfmark', exit_code: 0 }],
            packages: [],
            packages_more: 0,
          },
        } as TrialResult['steps'][number],
        {
          step_id: 'apply',
          plugin: 'civex.apply@1',
          status: 'success',
          inputs: {},
          outputs: {},
          duration_seconds: 0,
          error: null,
          depends_on: ['mark'],
        },
      ],
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('[]', { status: 200 })),
    )
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <Outcome result={trial} plugins={[]} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    const setup = screen.getByRole('region', { name: 'Setting up' })
    expect(setup).toHaveTextContent('python:3.12')
    expect(screen.getByLabelText('Passed on')).toHaveTextContent(
      'Passed shelf: B-01 to Saving',
    )
    const mark = screen.getByRole('region', { name: 'Step 1' })
    await userEvent.click(within(mark).getAllByRole('button')[0])
    expect(within(mark).getByText('Book 01')).toBeInTheDocument()
    expect(within(mark).getByText('shelf: B-01')).toBeInTheDocument()
    expect(within(mark).queryByText('sandbox reused')).toBeNull()
    // A value it took is said once, under Got.
    expect(within(mark).getAllByText(/B-$/)).toHaveLength(1)
    vi.unstubAllGlobals()
  })
})
