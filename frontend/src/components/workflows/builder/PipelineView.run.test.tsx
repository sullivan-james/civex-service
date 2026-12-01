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
const watchTry = vi.hoisted(() =>
  vi.fn().mockResolvedValue({ record_id: null, steps: [] }),
)
vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: { sources: vi.fn().mockResolvedValue([]), tryMany, watchTry },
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

function show(
  content: string,
  asks: { name: string; label: string }[] = [],
  steps: DraftStep[] = [run('read'), run('clean')],
) {
  const draft = { ...emptyDraft(), name: 'W', schema: 'r', steps }
  return (
    <QueryClientProvider client={new QueryClient()}>
      <ThemeProvider>
        <MemoryRouter>
          <SampleProvider stem="w" schema="r" kind="Recording" asks={asks}>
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
  it('asks for the files a workflow is started with, and gives them to every Run', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    localStorage.clear()
    tryMany.mockReset()
    tryMany.mockResolvedValue({ sampled: false, trials: [] })
    render(show('v1', [{ name: 'files', label: 'Selection tables' }]))
    const user = userEvent.setup()
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /^Test$/ })).toBeEnabled(),
    )
    await user.click(screen.getByRole('button', { name: /^Test$/ }))
    expect(
      await screen.findByText('Add the files this workflow is started with.'),
    ).toBeInTheDocument()
    expect(tryMany).not.toHaveBeenCalled()
    const file = new File(['a\tb'], 'one.txt')
    await user.upload(screen.getByLabelText('Files for Selection tables'), file)
    expect(
      screen.getByText('with 1 file · Selection tables'),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Test$/ }))
    await waitFor(() => expect(tryMany).toHaveBeenCalled())
    expect(tryMany.mock.calls[0][2]).toEqual({ files: [file] })
  })

  it('pins what a step needs fixed on its card, and never shows a status code', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    localStorage.clear()
    const { ApiError } = await import('../../../api/client')
    tryMany.mockRejectedValue(
      new ApiError(
        [{ step: 'clean', message: "Step 'clean' uses a plugin that is gone" }],
        422,
      ),
    )
    render(show('v1'))
    const user = userEvent.setup()
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /^Test$/ })).toBeEnabled(),
    )
    await user.click(screen.getByRole('button', { name: /^Test$/ }))
    expect(
      await screen.findByText('Can’t test: 1 step needs fixing'),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/Step 'clean' uses a plugin that is gone/),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Fix this step' })).toHaveAttribute(
      'href',
      '/w/steps/2',
    )
    expect(screen.queryByText(/HTTP/)).toBeNull()
  })

  it('names the sample, runs it, and shows what each step gave between the cards', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    localStorage.clear()
    tryMany.mockReset()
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
      expect(screen.getByRole('button', { name: /^Test$/ })).toBeEnabled(),
    )
    await user.click(screen.getByRole('button', { name: /^Test$/ }))
    const line = await screen.findByText('table · 4 rows × 2 cols')
    // Test is one trial of every step, as a real run is.
    expect(tryMany).toHaveBeenCalledWith(
      'v1',
      ['rec-1'],
      {},
      1,
      {},
      undefined,
      undefined,
      {},
      expect.any(String),
    )
    expect(screen.getByText('Annotation: Y')).toBeInTheDocument()
    // One line by default; the first rows on a click.
    expect(screen.queryByText('Selection')).toBeNull()
    await user.click(line)
    expect(screen.getByText('Selection')).toBeInTheDocument()
    // A card's own Run runs up to that step.
    await user.click(screen.getByRole('button', { name: 'Test up to step 1' }))
    expect(tryMany).toHaveBeenLastCalledWith(
      'v1',
      ['rec-1'],
      {},
      1,
      {},
      'read',
      undefined,
      {},
      expect.any(String),
    )
    // Once the workflow has changed, what it gave is marked out of date.
    rerender(show('v2'))
    expect(screen.getAllByText('· out of date').length).toBeGreaterThan(0)
  })
})

describe('a test as it goes', () => {
  it('says where each step is while it runs, then marks a built step prepared', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    localStorage.clear()
    tryMany.mockReset()
    let finish: (v: unknown) => void = () => {}
    tryMany.mockReturnValue(new Promise((r) => (finish = r)))
    watchTry.mockResolvedValue({
      record_id: 'rec-1',
      steps: [
        { id: 'read', state: 'preparing', seconds: 2, log: [] },
        { id: 'clean', state: 'waiting', seconds: null, log: [] },
      ],
    })
    const built = {
      ...run('read'),
      run: { ...run('read').run!, setup: ['pip install pandas'] },
    }
    render(show('v1', [], [built, run('clean')]))
    const user = userEvent.setup()
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /^Test$/ })).toBeEnabled(),
    )
    await user.click(screen.getByRole('button', { name: /^Test$/ }))
    expect(
      await screen.findByText(/Preparing… .*\(first run only\)/, undefined, {
        timeout: 3000,
      }),
    ).toBeInTheDocument()
    expect(screen.getByText('Waiting')).toBeInTheDocument()
    // The test named itself so the page could follow it.
    expect(watchTry).toHaveBeenCalledWith(tryMany.mock.calls[0][8])
    finish({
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
            steps: [exec('read', {}), exec('clean', {})],
          },
        },
      ],
    })
    expect(await screen.findByText('prepared')).toBeInTheDocument()
    expect(screen.queryByText(/Preparing…/)).toBeNull()
  })
})
