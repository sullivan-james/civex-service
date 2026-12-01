import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { SourceGroup } from '../../../api/workflows'
import { RunThisStep } from './RunThisStep'

let groups: SourceGroup[] = []
vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: { sources: vi.fn(() => Promise.resolve(groups)) },
}))

const group = (step: number, state: 'ran' | 'new'): SourceGroup => ({
  origin: 'step',
  step,
  id: `s${step}`,
  state,
  entries: [],
})

function renderIt() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <RunThisStep
          step="s3"
          index={2}
          content="name: w"
          scripts={{}}
          plugins={[]}
          declared={[]}
          schema="recording"
          onDeclare={() => {}}
          onFailedLine={() => {}}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Run this step, as a notebook cell', () => {
  it('says which earlier steps it runs first', async () => {
    groups = [group(1, 'new'), group(2, 'new')]
    renderIt()
    expect(
      await screen.findByRole('button', {
        name: 'Run steps 1–2, then this one',
      }),
    ).toBeInTheDocument()
  })

  it('runs just this step when the earlier ones are current', async () => {
    groups = [group(1, 'ran'), group(2, 'ran')]
    renderIt()
    await screen.findByRole('button', { name: 'Run this step' })
    expect(screen.queryByText(/then this one/)).toBeNull()
  })
})
