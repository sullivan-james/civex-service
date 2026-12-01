import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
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
