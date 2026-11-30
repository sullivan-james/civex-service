import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { emptyDraft, type DraftStep } from '../../../utils/workflowModel'
import { flowOf } from '../../../utils/workflowFlow'
import { ThemeProvider } from '../../../hooks/useTheme'
import { PipelineView } from './PipelineView'

vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: { sources: vi.fn().mockResolvedValue([]) },
}))
vi.mock('../../../api/records', async (original) => ({
  ...(await original<typeof import('../../../api/records')>()),
  recordsApi: { counts: vi.fn().mockResolvedValue({}) },
}))

const run = (id: string, inputs: Record<string, string> = {}): DraftStep => ({
  id,
  plugin: '',
  config: {},
  inputs,
  condition: '',
  run: { command: 'x', image: '', setup: [], files: [], outputs: ['out'] },
})

describe('moving a step', () => {
  it('is refused past a step it uses or that uses it, with the reason', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    const steps = [run('a'), run('b', { x: 'a.out' }), run('c')]
    const draft = { ...emptyDraft(), name: 'W', schema: 'r', steps }
    const onMove = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ThemeProvider>
          <MemoryRouter>
            <PipelineView
              draft={draft}
              kind="Rec"
              plugins={[]}
              flows={flowOf(draft, [], [])}
              loopOf={() => null}
              needs={() => false}
              startNeeds={false}
              focus={null}
              onFocus={() => {}}
              base="/w"
              add={null}
              content=""
              scripts={{}}
              schemas={[]}
              onMove={onMove}
            />
          </MemoryRouter>
        </ThemeProvider>
      </QueryClientProvider>,
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'More for step 2' }))
    // step 2 uses step 1's result: it can't go above it
    expect(screen.getByRole('menuitem', { name: /Move up/ })).toBeDisabled()
    expect(screen.getByText('uses Step 1’s out')).toBeInTheDocument()
    await user.click(screen.getByRole('menuitem', { name: /Move down/ }))
    expect(onMove).toHaveBeenCalledWith(1, 1)
  })
})
