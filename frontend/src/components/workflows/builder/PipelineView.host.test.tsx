import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { emptyDraft, type DraftStep } from '../../../utils/workflowModel'
import { flowOf } from '../../../utils/workflowFlow'
import { ThemeProvider } from '../../../hooks/useTheme'
import type { TrialStage } from '../../../api/workflows'
import { SampleBar, SampleProvider } from '../Sample'
import { PipelineView } from './PipelineView'

const tryOnHost = vi.hoisted(() => vi.fn())
vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: { sources: vi.fn().mockResolvedValue([]), tryOnHost },
}))
const record = { id: 'rec-1', natural_name: 'r1', data: {} }
vi.mock('../../../api/records', async (original) => ({
  ...(await original<typeof import('../../../api/records')>()),
  recordsApi: {
    listAll: vi.fn(async () => ({ items: [record], total: 1 })),
    get: vi.fn(async () => record),
  },
}))
vi.mock('../../../hooks/useFeatures', () => ({
  useFeatures: () => new Set(['hosted_runs']),
  useHasFeature: () => () => true,
}))

const run = (id: string): DraftStep => ({
  id,
  plugin: '',
  config: {},
  inputs: {},
  condition: '',
  run: { command: 'x', image: '', setup: [], files: [], outputs: [] },
})

function show() {
  const draft = {
    ...emptyDraft(),
    name: 'W',
    schema: 'r',
    steps: [run('read'), run('clean')],
  }
  return (
    <QueryClientProvider client={new QueryClient()}>
      <ThemeProvider>
        <MemoryRouter>
          <SampleProvider stem="w" schema="r" kind="Recording" asks={[]}>
            <SampleBar base="/w" content="v1" scripts={{}} />
            <PipelineView
              draft={draft}
              kind="Recording"
              plugins={[]}
              flows={flowOf(draft, [], [])}
              loopOf={() => null}
              needs={() => false}
              startNeeds={false}
              focus={null}
              onFocus={() => {}}
              base="/w"
              content="v1"
              scripts={{}}
              schemas={[]}
              onMove={() => {}}
            />
          </SampleProvider>
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>
  )
}

describe('a test the host runs', () => {
  it('says it has not started, or waits for a runner, rather than testing', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    localStorage.clear()
    let stage: (s: TrialStage | null) => void = () => {}
    tryOnHost.mockImplementation(
      (...args: unknown[]) =>
        new Promise(() => {
          stage = args[11] as typeof stage
          stage('queued')
        }),
    )
    render(show())
    const user = userEvent.setup()
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /^Test$/ })).toBeEnabled(),
    )
    await user.click(screen.getByRole('button', { name: /^Test$/ }))
    expect(
      (await screen.findAllByText(/^Waiting to start… \d+ s$/)).length,
    ).toBeGreaterThan(0)
    expect(screen.queryByText(/^Testing… \d+ s$/)).toBeNull()
    stage('waiting_for_runner')
    expect(
      (await screen.findAllByText(/^Waiting for a runner… \d+ s$/)).length,
    ).toBeGreaterThan(0)
  })
})
