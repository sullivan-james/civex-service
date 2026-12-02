import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import type { RunNote } from '../../api/workflows'
import JobStatusBadge from './JobStatusBadge'
import RunWarnings, { groupNotes } from './RunWarnings'

const note = (over: Partial<RunNote> = {}): RunNote => ({
  level: 'warn',
  step: 'check',
  message: 'low volume',
  record: null,
  ...over,
})

describe('groupNotes', () => {
  it('puts notes about no record first and keeps a record together', () => {
    const groups = groupNotes([
      note({ record: 'r1', message: 'a' }),
      note({ message: 'run-wide' }),
      note({ record: 'r1', message: 'b' }),
      note({ record: 'r2', message: 'c' }),
    ])
    expect(groups.map(([k]) => k)).toEqual([null, 'r1', 'r2'])
    expect(groups[1][1].map((n) => n.message)).toEqual(['a', 'b'])
  })
})

describe('JobStatusBadge', () => {
  it('says a completed run with warnings finished with problems', () => {
    render(<JobStatusBadge status="completed" warnings={2} />)
    expect(screen.getByText(/Finished with problems/)).toBeTruthy()
    expect(screen.getByTitle('2 warnings')).toBeTruthy()
  })
  it('keeps a clean run as completed', () => {
    render(<JobStatusBadge status="completed" />)
    expect(screen.getByText('Done')).toBeTruthy()
  })
  it('counts one warning in the singular', () => {
    render(<JobStatusBadge status="completed" warnings={1} />)
    expect(screen.getByTitle('1 warning')).toBeTruthy()
  })
})

describe('RunWarnings', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify([]), { status: 200 })),
    )
  })
  it('shows each message with its step, and a failure as failed', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <RunWarnings
            notes={[note(), note({ level: 'fail', message: 'bad audio' })]}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.getByText('This run')).toBeTruthy()
    expect(screen.getByText(/low volume/)).toBeTruthy()
    expect(screen.getByText('failed')).toBeTruthy()
    expect(screen.getByText(/bad audio/)).toBeTruthy()
  })
  it('renders nothing without notes', () => {
    const { container } = render(<RunWarnings notes={[]} />)
    expect(container.innerHTML).toBe('')
  })
})

describe('JobStatusBadge, changes not allowed', () => {
  it('says how many were left out', () => {
    render(<JobStatusBadge status="completed" notAllowed={479} />)
    expect(screen.getByText(/479 not allowed/)).toBeInTheDocument()
  })
})
