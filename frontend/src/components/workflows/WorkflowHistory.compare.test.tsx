import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { WorkflowHistory } from './WorkflowHistory'

vi.mock('../../api/workflows', async (original) => {
  const row = (version: number) => ({
    version,
    by: 'ann',
    at: '2026-12-01T00:00:00Z',
    runs: 0,
  })
  return {
    ...(await original<typeof import('../../api/workflows')>()),
    workflowsApi: {
      history: vi.fn().mockResolvedValue({
        running: 1,
        newest: 3,
        enabled: true,
        versions: [row(1), row(2), row(3)],
        changes: [],
      }),
      version: vi.fn((_s: string, v: number) =>
        Promise.resolve({ version: v, content: `name: V${v}\n`, files: [] }),
      ),
    },
  }
})

describe('WorkflowHistory', () => {
  it('opens a version beside the one before it, or beside the running one', async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <WorkflowHistory stem="w" />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Version 3' }))
    expect(await screen.findByText('Version 2 → 3')).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: 'Compare with running' }),
    )
    expect(await screen.findByText('Version 1 → 3')).toBeInTheDocument()
  })
})
