import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { emptyDraft, type DraftStep } from '../../../utils/workflowModel'
import { flowOf } from '../../../utils/workflowFlow'
import { ThemeProvider } from '../../../hooks/useTheme'
import { SampleBar, SampleProvider } from '../Sample'
import { PipelineView } from './PipelineView'

const tryMany = vi.hoisted(() => vi.fn())
vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: { sources: vi.fn().mockResolvedValue([]), tryMany },
}))
const record = {
  id: 'rec-1',
  natural_name: '2021-02-18_0810',
  data: { table_file: 'x' },
}
vi.mock('../../../api/records', async (original) => ({
  ...(await original<typeof import('../../../api/records')>()),
  recordsApi: {
    listAll: vi.fn(async () => ({ items: [record], total: 1 })),
    get: vi.fn(async () => record),
  },
}))
vi.mock('../../../hooks/useFeatures', () => ({
  useFeatures: () => new Set(['local_workflows']),
  useHasFeature: () => () => true,
}))

const run = (id: string): DraftStep => ({
  id,
  plugin: '',
  config: {},
  inputs: {},
  condition: '',
  run: { command: 'x', image: '', setup: [], files: [], outputs: ['table'] },
})

const exec = (step_id: string, outputs: Record<string, unknown>) => ({
  step_id,
  plugin: '',
  status: 'success',
  inputs: {},
  outputs,
  duration_seconds: 0.6,
  error: null,
  depends_on: [],
})

function show(content: string) {
  const steps = [run('read'), run('clean')]
  const draft = { ...emptyDraft(), name: 'W', schema: 'r', steps }
  return (
    <QueryClientProvider client={new QueryClient()}>
      <ThemeProvider>
        <MemoryRouter>
          <SampleProvider stem="w" schema="r" kind="Recording">
            <SampleBar base="/w" content={content} scripts={{}} />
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
              add={null}
              content={content}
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

describe('running on the sample from the pipeline', () => {
  it('names the sample, runs it, and shows what each step gave between the cards', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    localStorage.clear()
    tryMany.mockResolvedValue({
      sampled: false,
      trials: [
        {
          record_id: 'rec-1',
          name: '2021-02-18_0810',
          problem: null,
          result: {
            ok: true,
            changes: [],
            would_start: {},
            error: null,
            log: null,
            steps: [
              exec('read', {
                table: {
                  encoding: 'inline',
                  columns: ['Selection', 'Annotation'],
                  data: {
                    Selection: [1, 2, 3, 4],
                    Annotation: ['y', 'm', 'y', 'n'],
                  },
                },
                log: ['x'],
              }),
              exec('clean', { Annotation: 'Y' }),
            ],
          },
        },
      ],
    })
    const user = userEvent.setup()
    const { rerender } = render(show('v1'))
    // The sample is the newest record, by name; nothing has run yet.
    expect(await screen.findByText('2021-02-18_0810')).toBeInTheDocument()
    expect(screen.queryByText(/rows ×/)).toBeNull()
    expect(
      screen.getByText('Runs on Recordings · when you start it'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/match now/)).toBeNull()
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /Run all/ })).toBeEnabled(),
    )
    await user.click(screen.getByRole('button', { name: /Run all/ }))
    const line = await screen.findByText('table · 4 rows × 2 columns')
    expect(tryMany).toHaveBeenCalledWith('v1', ['rec-1'], {}, 1, {}, undefined)
    expect(screen.getByText('Annotation: Y')).toBeInTheDocument()
    // One line by default; the first rows on a click.
    expect(screen.queryByText('Selection')).toBeNull()
    await user.click(line)
    expect(screen.getByText('Selection')).toBeInTheDocument()
    // A card's own Run runs up to that step.
    await user.click(screen.getByRole('button', { name: 'Run up to step 1' }))
    expect(tryMany).toHaveBeenLastCalledWith('v1', ['rec-1'], {}, 1, {}, 'read')
    // Once the workflow has changed, what it gave is marked out of date.
    rerender(show('v2'))
    expect(screen.getAllByText('· out of date').length).toBeGreaterThan(0)
  })
})
