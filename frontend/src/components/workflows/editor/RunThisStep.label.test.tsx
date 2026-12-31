import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { runKey } from '../Sample'
import { RunThisStep } from './RunThisStep'

let steps: Record<string, object> = {}
vi.mock('../Sample', async (original) => ({
  ...(await original<typeof import('../Sample')>()),
  useSample: () => ({ steps, toFix: {}, values: [], given: {}, running: null }),
}))

const ran = (key: string) => ({ key, at: 0, exec: { status: 'success' } })
const now = runKey('v2', {})

function renderIt() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <RunThisStep
          step="s3"
          before={['s1', 's2']}
          content="v2"
          scripts={{}}
          plugins={[]}
          onTest={() => {}}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Test this step, as a notebook cell', () => {
  it('says which steps above it runs first: not run, or from before a change', () => {
    steps = { s1: ran(runKey('v1', {})) }
    renderIt()
    expect(
      screen.getByRole('button', { name: 'Test steps 1–2, then this one' }),
    ).toBeInTheDocument()
  })

  it('runs just this step when those above are current', () => {
    steps = { s1: ran(now), s2: ran(now) }
    renderIt()
    screen.getByRole('button', { name: 'Test this step' })
  })
})
