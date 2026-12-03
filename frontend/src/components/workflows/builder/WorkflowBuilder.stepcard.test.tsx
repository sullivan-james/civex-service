import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { useState } from 'react'
import { ThemeProvider } from '../../../hooks/useTheme'
import type { StepInfo } from '../../../api/steps'
import {
  APPLY_STEP,
  emptyDraft,
  readDraft,
  writeDraft,
  type DraftStep,
  type WorkflowDraft,
} from '../../../utils/workflowModel'
import { checkDraft } from '../../../utils/workflowChecks'
import { WorkflowBuilder, type BuilderView } from './WorkflowBuilder'

const SAVE: StepInfo = {
  id: APPLY_STEP,
  name: 'Save to record',
  description: '',
  category: 'save',
  capabilities: [],
  inputs: [],
  outputs: [],
  config_schema: { properties: {} },
}

const code = (id: string): DraftStep => ({
  id,
  plugin: '',
  config: {},
  inputs: {},
  condition: '',
  run: { command: 'x', image: '', setup: [], files: [], outputs: [] },
})
const save: DraftStep = {
  id: 'apply',
  plugin: APPLY_STEP,
  config: {},
  inputs: {},
  condition: '',
}

beforeAll(() => {
  window.matchMedia ??= ((q: string) => ({
    matches: false,
    media: q,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})
beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response('[]', { headers: { 'Content-Type': 'application/json' } }),
    ),
  )
})
afterEach(() => vi.unstubAllGlobals())

let latest: WorkflowDraft
function Harness({
  initial,
  view,
}: {
  initial: WorkflowDraft
  view: BuilderView
}) {
  const [draft, setDraft] = useState(initial)
  return (
    <WorkflowBuilder
      draft={draft}
      // Each change goes through the YAML and back, as the editor page does.
      onChange={(next) => {
        const read = readDraft(writeDraft('', next))
        const now = read.ok ? read.draft : next
        latest = now
        setDraft(now)
      }}
      plugins={[SAVE]}
      schemas={[]}
      collections={[]}
      errors={new Map()}
      problems={checkDraft(draft, null)}
      showMissing={false}
      view={view}
      content="name: w"
    />
  )
}

function renderIt(view: BuilderView = 'pipeline') {
  const initial = {
    ...emptyDraft(),
    name: 'W',
    schema: 'r',
    steps: [code('ctr'), save],
  }
  latest = initial
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <ThemeProvider>
        <MemoryRouter>
          <Harness initial={initial} view={view} />
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

describe('a step card', () => {
  it('open for editing has one header, its actions in the menu', async () => {
    renderIt({ step: 1 })
    expect(
      screen.getAllByRole('button', { name: /^Rename step 2:/ }),
    ).toHaveLength(1)
    expect(
      screen.getAllByText('Save to record', { selector: 'button' }),
    ).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'Move up' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Remove step' })).toBeNull()
    await userEvent
      .setup()
      .click(screen.getByRole('button', { name: 'More for step 2' }))
    for (const item of [/^Rename/, /^Move up/, /^Move down/, /^Remove step/])
      expect(screen.getByRole('menuitem', { name: item })).toBeInTheDocument()
  })

  it('Save to record says in one line what the step above made', () => {
    renderIt({ step: 1 })
    expect(
      screen.getAllByText('Saves what step 1 (ctr) made').length,
    ).toBeGreaterThan(0)
    expect(screen.queryByText(/Saves changes from/)).toBeNull()
  })

  it('is renamed in place, kept through the YAML, the id unchanged', async () => {
    renderIt()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Rename step 1: Ctr' }))
    const box = screen.getByRole('textbox', { name: 'Name of step 1' })
    await user.clear(box)
    await user.type(box, 'Count calls{Enter}')
    expect(latest.steps[0]).toMatchObject({ id: 'ctr', name: 'Count calls' })
    expect(writeDraft('', latest)).toContain('name: Count calls')
    expect(
      screen.getByRole('button', { name: 'Rename step 1: Count calls' }),
    ).toBeInTheDocument()
    // The step that takes what it made names it by its new name.
    expect(
      screen.getByText('Saves what step 1 (Count calls) made'),
    ).toBeInTheDocument()
  })

  it('Escape leaves the name as it was; Rename in the menu opens the box', async () => {
    renderIt()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'More for step 1' }))
    await user.click(screen.getByRole('menuitem', { name: 'Rename' }))
    const box = screen.getByRole('textbox', { name: 'Name of step 1' })
    expect(box).toHaveFocus()
    await user.clear(box)
    await user.type(box, 'Nope{Escape}')
    expect(screen.queryByRole('textbox', { name: 'Name of step 1' })).toBeNull()
    expect(latest.steps[0].name).toBeUndefined()
    const card = screen.getByRole('button', {
      name: 'Rename step 1: Ctr',
    })
    expect(within(card).getByText('Ctr')).toBeInTheDocument()
  })
})
