import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { emptyDraft } from '../../../utils/workflowModel'
import { ThemeProvider } from '../../../hooks/useTheme'
import { WorkflowBuilder } from './WorkflowBuilder'

vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: {
    sources: vi.fn().mockResolvedValue([]),
    stepFolders: vi.fn().mockResolvedValue([]),
  },
}))
vi.mock('../../../api/records', async (original) => ({
  ...(await original<typeof import('../../../api/records')>()),
  recordsApi: { counts: vi.fn().mockResolvedValue({}) },
}))

describe('Add a step', () => {
  it('hands the new step on so the editor opens it, and commands start in Python', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    const onAdded = vi.fn()
    const onChange = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ThemeProvider>
          <MemoryRouter>
            <WorkflowBuilder
              draft={{ ...emptyDraft(), name: 'W', schema: 'recording' }}
              onChange={onChange}
              plugins={[]}
              schemas={[]}
              collections={[]}
              errors={new Map()}
              problems={{}}
              showMissing={false}
              view="pipeline"
              base="/workflows/w/edit"
              onAdded={onAdded}
            />
          </MemoryRouter>
        </ThemeProvider>
      </QueryClientProvider>,
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /Add a step/ }))
    await user.click(screen.getByRole('menuitem', { name: 'Run commands' }))
    expect(onAdded).toHaveBeenCalledWith('run')
    const next = onChange.mock.calls[0][0]
    expect(next.steps[0].id).toBe('run')
    expect(next.image).toMatch(/^python:3\.12-slim@sha256:[0-9a-f]{64}$/)
  })
})
