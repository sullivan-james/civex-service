import { describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { DEFAULT_ENVIRONMENT } from '../../../utils/workflowEnvironments'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { STEP_INFOS } from '../../../test/stepInfos'
import { emptyDraft, type DraftStep } from '../../../utils/workflowModel'
import { ThemeProvider } from '../../../hooks/useTheme'
import { WorkflowBuilder } from './WorkflowBuilder'

vi.mock('../../../api/records', async (original) => ({
  ...(await original<typeof import('../../../api/records')>()),
  recordsApi: { counts: vi.fn().mockResolvedValue({}) },
}))

describe('Add a step', () => {
  it('hands the new step on so the editor opens it, and a first commands step runs on the hub in the default environment', async () => {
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
    await user.click(screen.getByRole('button', { name: /^Add a step/ }))
    await user.click(screen.getByRole('button', { name: /^Command/ }))
    expect(onAdded).toHaveBeenCalledWith('run', 0)
    const next = onChange.mock.calls[0][0]
    expect(next.steps[0].id).toBe('run')
    expect(next.environment).toEqual({
      image: DEFAULT_ENVIRONMENT,
      layers: [],
    })
  })
})

const step = (id: string, uses: string): DraftStep => ({
  id,
  uses,
  config: { keep: id },
  gets: {},
  gives: {},
  condition: '',
})

function mount(
  steps: ReturnType<typeof step>[],
  view: 'pipeline' | 'all' = 'pipeline',
) {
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
            draft={{ ...emptyDraft(), name: 'W', schema: 'recording', steps }}
            onChange={onChange}
            plugins={STEP_INFOS}
            schemas={[]}
            collections={[]}
            errors={new Map()}
            problems={{}}
            showMissing={false}
            view={view}
            base="/workflows/w/edit"
            onAdded={onAdded}
          />
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  )
  return { onAdded, onChange, user: userEvent.setup() }
}

describe('the step chooser', () => {
  it('inserts a step of the chosen kind between two others and touches neither', async () => {
    const a = step('a', 'civex/records')
    const b = step('b', 'civex/save')
    const { onAdded, onChange, user } = mount([a, b])
    await user.click(
      screen.getByRole('button', { name: 'Insert a step before step 2' }),
    )
    const chooser = screen.getByRole('region', { name: 'Choose a step' })
    // Each kind says what it does in one line.
    expect(
      within(chooser).getByText(/^Records of one kind as a table/),
    ).toBeTruthy()
    await user.click(within(chooser).getByRole('button', { name: /^Save/ }))
    const next = onChange.mock.calls[0][0]
    expect(next.steps.map((s: { id: string }) => s.id)).toEqual([
      'a',
      'save',
      'b',
    ])
    expect(next.steps[1].uses).toBe('civex/save')
    expect(next.steps[0]).toEqual(a)
    expect(next.steps[2]).toEqual(b)
    expect(onAdded).toHaveBeenCalledWith('save', 1)
    expect(screen.queryByRole('region', { name: 'Choose a step' })).toBeNull()
  })

  it('offers a place before the first step and after the last', async () => {
    const { onChange, user } = mount([step('a', 'civex/records')])
    await user.click(
      screen.getByRole('button', { name: 'Insert a step before step 1' }),
    )
    await user.click(screen.getByRole('button', { name: /^Command/ }))
    expect(
      onChange.mock.calls[0][0].steps.map((s: { id: string }) => s.id),
    ).toEqual(['run', 'a'])
  })

  it('finds a kind by its name or what it does', async () => {
    const { onChange, user } = mount([])
    await user.click(screen.getByRole('button', { name: /^Add a step/ }))
    await user.type(screen.getByLabelText('Search steps'), 'all together')
    const chooser = screen.getByRole('region', { name: 'Choose a step' })
    expect(
      within(chooser)
        .getAllByRole('button', { name: /^(?!Cancel)/ })
        .map((b) => b.textContent),
    ).toEqual([
      'SaveSaves rows or files as records, all together when the run ends.',
    ])
    await user.clear(screen.getByLabelText('Search steps'))
    await user.type(screen.getByLabelText('Search steps'), 'nothing like it')
    expect(within(chooser).getByText('No step matches.')).toBeTruthy()
    expect(onChange).not.toHaveBeenCalled()
  })

  it('makes nothing on Cancel or Escape', async () => {
    const { onChange, onAdded, user } = mount(
      [step('a', 'civex/records')],
      'all',
    )
    await user.click(screen.getByRole('button', { name: /^Add a step/ }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('region', { name: 'Choose a step' })).toBeNull()
    await user.click(screen.getByRole('button', { name: /^Add a step/ }))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('region', { name: 'Choose a step' })).toBeNull()
    expect(onChange).not.toHaveBeenCalled()
    expect(onAdded).not.toHaveBeenCalled()
  })

  it('shows a step loaded without a kind as broken', () => {
    mount([step('a', '')])
    expect(screen.getByText(/It doesn’t say what it does/)).toBeTruthy()
    expect(screen.getByText('Step without a kind')).toBeTruthy()
  })
})
