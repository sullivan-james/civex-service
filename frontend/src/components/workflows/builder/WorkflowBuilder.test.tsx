import {
  beforeAll,
  describe,
  expect,
  it,
  vi,
  beforeEach,
  afterEach,
} from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { ThemeProvider } from '../../../hooks/useTheme'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { useState } from 'react'
import type { StepInfo } from '../../../api/steps'
import type { Schema } from '../../../api/schemas'
import {
  emptyDraft,
  readDraft,
  writeDraft,
  type WorkflowDraft,
} from '../../../utils/workflowModel'
import { checkDraft } from '../../../utils/workflowChecks'
import { WorkflowBuilder, type BuilderView } from './WorkflowBuilder'
import { workflowsApi, type Workflow } from '../../../api/workflows'

const plugin = (over: Partial<StepInfo>): StepInfo => ({
  id: 'x',
  name: 'X',
  description: '',
  category: 'data-sources',
  capabilities: [],
  inputs: [],
  outputs: [],
  config_schema: { properties: {} },
  ...over,
})

const PLUGINS: StepInfo[] = [
  plugin({
    id: 'civex.load_file',
    name: 'Read a file',
    outputs: [
      {
        name: 'bytes',
        type: 'bytes',
        required: true,
        description: 'The file’s contents.',
      },
      {
        name: 'filename',
        type: 'string',
        required: true,
        description: 'Its name.',
      },
    ],
    config_schema: {
      properties: {
        field: {
          type: 'string',
          title: 'File field',
          'x-civex': { kind: 'field', dtypes: ['file'] },
        } as never,
      },
      required: ['field'],
    },
  }),
  plugin({
    id: 'civex.parse_table',
    name: 'Read a table from a file',
    inputs: [
      {
        name: 'bytes',
        type: 'bytes',
        required: true,
        description: 'Raw file bytes.',
      },
    ],
    outputs: [
      {
        name: 'table',
        type: 'table',
        required: true,
        description: 'The table.',
      },
    ],
    config_schema: {
      properties: {
        delimiter: {
          type: 'string',
          default: ',',
          title: 'Columns separated by',
          'x-civex': {
            kind: 'choice',
            choices: [
              { value: ',', label: 'Commas' },
              { value: 'tab', label: 'Tabs' },
            ],
          },
        } as never,
        encoding: {
          type: 'string',
          default: 'utf-8',
          title: 'Text encoding',
          'x-civex': { advanced: true },
        } as never,
      },
    },
  }),
]

const SCHEMAS: Schema[] = [
  {
    id: 's1',
    name: 'recording',
    label: 'Recording',
    description: null,
    parent_id: null,
    display_template: null,
    fields: [
      {
        id: 'f1',
        name: 'audio',
        label: 'Audio',
        type: 'file',
        required: false,
        restrictions: {},
        default: null,
        position: 0,
      },
      {
        id: 'f2',
        name: 'notes',
        label: 'Notes',
        type: 'string',
        required: false,
        restrictions: {},
        default: null,
        position: 1,
      },
    ],
    deleted_at: null,
  },
]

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
const keep = (d: WorkflowDraft) => {
  latest = d
}
function Harness({
  initial,
  stem,
  view = 'all',
  test,
  yaml = false,
}: {
  initial: WorkflowDraft
  stem?: string
  view?: BuilderView
  test?: { canRun: boolean }
  /** Each change goes through the YAML and back, as the editor page does. */
  yaml?: boolean
}) {
  const [draft, setDraft] = useState(initial)
  return (
    <WorkflowBuilder
      draft={draft}
      onChange={(next) => {
        const read = yaml ? readDraft(writeDraft('', next)) : null
        const now = read?.ok ? read.draft : next
        keep(now)
        setDraft(now)
      }}
      plugins={PLUGINS}
      schemas={SCHEMAS}
      collections={[]}
      errors={new Map()}
      problems={checkDraft(draft, null)}
      showMissing={false}
      view={view}
      stem={stem}
      content="name: w"
      test={test}
    />
  )
}

function renderIt(
  initial: WorkflowDraft,
  stem?: string,
  more: { view?: BuilderView; test?: { canRun: boolean }; yaml?: boolean } = {},
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <MemoryRouter>
          <Harness initial={initial} stem={stem} {...more} />
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

beforeAll(() => {
  window.matchMedia ??= ((q: string) => ({
    matches: false,
    media: q,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

/** Add a step, then pick one kind in the chooser (by its name). */
async function add(user: ReturnType<typeof userEvent.setup>, item: string) {
  await user.click(screen.getByRole('button', { name: /^Add a step/ }))
  await user.click(
    await screen.findByRole('button', {
      name: new RegExp(`^${item.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`),
    }),
  )
}

describe('WorkflowBuilder', () => {
  it('names a new step for its action and wires it to the step before', async () => {
    const user = userEvent.setup()
    renderIt({ ...emptyDraft(), name: 'Tables', schema: 'recording' })

    await add(user, 'Read a file')
    await add(user, 'Read a table from a file')

    expect(latest.steps.map((s) => s.id)).toEqual([
      'read_a_file',
      'read_a_table_from_a_file',
    ])
    expect(latest.steps[1].inputs).toEqual({ bytes: 'read_a_file.bytes' })
  })

  it('offers only the fields a setting can take, by name', async () => {
    const user = userEvent.setup()
    renderIt({
      ...emptyDraft(),
      name: 'x',
      schema: 'recording',
      steps: [
        {
          id: 'read',
          plugin: 'civex.load_file',
          config: {},
          inputs: {},
          condition: '',
        },
      ],
    })
    const picker = screen.getByLabelText(/File field/)
    const options = within(picker)
      .getAllByRole('option')
      .map((o) => o.textContent)
    expect(options).toEqual(['— choose a field —', 'Audio'])
    await user.selectOptions(picker, 'audio')
    expect(latest.steps[0].config).toEqual({ field: 'audio' })
  })

  it('keeps rare settings under More settings and choices as a list', () => {
    renderIt({
      ...emptyDraft(),
      name: 'x',
      schema: 'recording',
      steps: [
        {
          id: 'parse',
          plugin: 'civex.parse_table',
          config: {},
          inputs: {},
          condition: '',
        },
      ],
    })
    expect(screen.queryByLabelText(/Text encoding/)).toBeNull()
    expect(screen.getByRole('button', { name: /^More$/ })).toBeInTheDocument()
    // The default is shown by its name, not the character.
    expect(screen.getByLabelText(/Columns separated by/)).toHaveDisplayValue(
      'Commas',
    )
  })

  it('fills a date pattern and its format together from the dialog', async () => {
    const user = userEvent.setup()
    const taking = plugin({
      id: 'civex.extract_from_filename',
      name: 'Take a value from a file name',
      config_schema: {
        properties: {
          pattern: {
            type: 'string',
            title: 'The part of the name to take',
            'x-civex': {
              kind: 'pattern',
              on: 'field',
              date_format: 'date_format',
              read_as: 'output_type',
            },
          } as never,
          output_type: { type: 'string', title: 'Read it as' } as never,
          date_format: { type: 'string', title: 'Date format' } as never,
        },
      },
    })
    PLUGINS.push(taking)
    try {
      renderIt({
        ...emptyDraft(),
        name: 'x',
        schema: 'recording',
        steps: [
          {
            id: 'take',
            plugin: 'civex.extract_from_filename',
            config: { output_type: 'date' },
            inputs: {},
            condition: '',
          },
        ],
      })
      await user.click(
        screen.getByRole('button', {
          name: 'The part of the name to take',
        }),
      )
      await user.click(screen.getByText('Write the pattern yourself'))
      await user.type(screen.getByLabelText('Pattern'), 'YYYYMMDD')
      await user.click(screen.getByRole('button', { name: 'Use this pattern' }))
      // Both settings change in one update: neither undoes the other.
      expect(latest.steps[0].config).toEqual({
        output_type: 'date',
        pattern: '([0-9]{8})',
        date_format: 'YYYYMMDD',
      })
    } finally {
      PLUGINS.pop()
    }
  })

  it('warns that watching every field can start it again when it saves', async () => {
    const user = userEvent.setup()
    const saving = plugin({
      id: 'civex.save_field',
      name: 'Set a field',
      capabilities: ['update_record'],
    })
    PLUGINS.push(saving)
    try {
      renderIt({
        ...emptyDraft(),
        name: 'x',
        schema: 'recording',
        steps: [
          {
            id: 'set',
            plugin: 'civex.save_field',
            config: {},
            inputs: {},
            condition: '',
          },
        ],
      })
      await user.click(
        screen.getByRole('checkbox', { name: /When a Recording changes/ }),
      )
      expect(
        screen.getByText(/can start it again by its own save/),
      ).toBeInTheDocument()
    } finally {
      PLUGINS.pop()
    }
  })

  it('shows the options of a step folder as a form and writes them to with', async () => {
    const folders = [
      {
        path: 'contour',
        name: 'Contour statistics',
        description: null,
        options: [
          {
            name: 'threshold',
            type: 'number',
            label: 'Threshold',
            default: 0.5,
            required: false,
            choices: [],
          },
          {
            name: 'mode',
            type: 'choice',
            label: 'Mode',
            default: 'fast',
            required: false,
            choices: ['fast', 'full'],
          },
        ],
      },
    ]
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify(folders), {
            headers: { 'Content-Type': 'application/json' },
          }),
      ),
    )
    const user = userEvent.setup()
    renderIt({ ...emptyDraft(), name: 'W', schema: 'recording' }, 'w')

    await add(user, 'Contour statistics')
    expect(latest.steps[0].uses).toBe('./contour')
    expect(screen.getByLabelText('Threshold')).toHaveValue(0.5)
    expect(screen.getByLabelText('Mode')).toHaveValue('fast')

    const input = screen.getByLabelText('Threshold')
    await user.clear(input)
    await user.type(input, '0.7')
    expect(latest.steps[0].with).toEqual({ threshold: 0.7 })
  })
})

describe('the editor: Starts when, Runs for, steps', () => {
  it('adds a step that runs commands, in a listed environment, with setup', async () => {
    const user = userEvent.setup()
    renderIt({ ...emptyDraft(), name: 'Stats', schema: 'recording' })

    await add(user, 'Code file')
    expect(screen.getByLabelText('Commands')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Change' }))
    await user.selectOptions(screen.getByLabelText('Environment'), 'python')
    await user.click(
      screen.getByRole('button', { name: '+ Prepare the environment' }),
    )
    await user.type(screen.getByLabelText(/Prepare/), 'pip install numpy')

    const run = latest.steps[0].run
    expect(run).toEqual({
      command: '',
      image: expect.stringMatching(/^python:3\.12-slim@sha256:[0-9a-f]{64}$/),
      setup: ['pip install numpy'],
      files: [],
      outputs: [],
    })
    expect(latest.steps[0].id).toBe('run')
  })

  it('takes an image of your own', async () => {
    const user = userEvent.setup()
    renderIt({ ...emptyDraft(), name: 'Stats', schema: 'recording' })
    await add(user, 'Code file')
    await user.click(screen.getByRole('button', { name: 'Change' }))
    await user.selectOptions(screen.getByLabelText('Environment'), 'own')
    await user.type(screen.getByLabelText('Image'), 'ghcr.io/me/tool:1')
    expect(latest.steps[0].run?.image).toBe('ghcr.io/me/tool:1')
  })

  it('turns on a schedule, which needs a host, and says so beside the field', async () => {
    const user = userEvent.setup()
    renderIt({ ...emptyDraft(), name: 'Nightly', schema: 'recording' })
    await user.click(screen.getByRole('checkbox', { name: 'On a schedule' }))
    expect(latest.schedule).toMatchObject({ cron: '0 3 * * *' })
    expect(latest.runsOn).toBe('server')

    await user.selectOptions(screen.getByLabelText('Every'), 'custom')
    const cron = screen.getByLabelText('Schedule (UTC)')
    await user.clear(cron)
    await user.type(cron, '61 * * * *')
    expect(screen.getByText(/outside 0-59/)).toBeInTheDocument()
  })

  it('puts the schedule’s records under the schedule, with no count', async () => {
    const user = userEvent.setup()
    renderIt({ ...emptyDraft(), name: 'Nightly', schema: 'recording' })
    expect(screen.queryByText(/Each time the schedule comes round/)).toBeNull()
    await user.click(screen.getByRole('checkbox', { name: 'On a schedule' }))
    expect(
      screen.getByRole('checkbox', {
        name: /Each time the schedule comes round/,
      }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Which ones')).toBeNull()
    expect(screen.queryByRole('region', { name: 'Which ones' })).toBeNull()
  })

  it('starts after another workflow, chosen from the others', async () => {
    const row = (name: string): Workflow => ({
      name,
      description: null,
      steps: 1,
      filename: `${name}.yaml`,
      stem: name,
      record_schema: null,
      inputs: null,
      runs_on: [],
      enabled: true,
    })
    vi.spyOn(workflowsApi, 'list').mockResolvedValue([
      row('Stats'),
      row('Import'),
    ])
    vi.spyOn(workflowsApi, 'get').mockResolvedValue({
      ...row('Import'),
      content: 'name: Import\nruns_on: server\nsteps: []\n',
      step_list: [],
      triggers: null,
    })
    const user = userEvent.setup()
    renderIt({ ...emptyDraft(), name: 'Stats', schema: 'recording' })
    await user.click(
      screen.getByRole('checkbox', { name: 'When another workflow finishes' }),
    )
    const pick = screen.getByRole('combobox', { name: 'Workflow' })
    await screen.findByRole('option', { name: 'Import' })
    expect(within(pick).queryByRole('option', { name: 'Stats' })).toBeNull() // not itself
    await user.selectOptions(pick, 'Import')
    expect(latest.after).toEqual({ workflow: 'Import', when: 'succeeded' })
    await user.click(screen.getByRole('radio', { name: 'either way' }))
    expect(latest.after).toEqual({ workflow: 'Import', when: 'finished' })
    // It runs on a host, this one on this computer.
    expect(
      await screen.findByText(/runs on a host and this one on this computer/),
    ).toBeInTheDocument()
    vi.restoreAllMocks()
  })

  it('holds what starts by itself to a filter, only with a kind of record', async () => {
    const user = userEvent.setup()
    const { unmount } = renderIt({ ...emptyDraft(), name: 'Loose' })
    expect(screen.queryByRole('checkbox', { name: /Only for/ })).toBeNull()
    unmount()
    renderIt(
      { ...emptyDraft(), name: 'Stats', schema: 'recording' },
      undefined,
      { yaml: true },
    )
    const row = screen.getByRole('checkbox', {
      name: 'Only for Recordings where…',
    })
    await user.click(row)
    // Nothing chosen yet: nothing written, and it stays ticked.
    expect(
      screen.getByText(/skipped when it starts by itself/),
    ).toBeInTheDocument()
    expect(row).toBeChecked()
    expect(latest.onlyWhere).toBeNull()
    await user.click(row)
    expect(screen.queryByText(/skipped when it starts by itself/)).toBeNull()
  })

  it('shows what the checks find beside the field they are about', () => {
    renderIt({ ...emptyDraft(), name: 'Stats', schema: 'recording' })
    // (server answers are placed by key: see workflowChecks.test)
    expect(screen.getByText(/· when you start it/)).toBeInTheDocument()
  })

  it('builds on the left and tests on the right, saying a test saves nothing', async () => {
    const user = userEvent.setup()
    const first = renderIt({
      ...emptyDraft(),
      name: 'Stats',
      schema: 'recording',
    })
    await add(user, 'Code file')
    first.unmount()
    renderIt(latest, undefined, { view: { step: 0 }, test: { canRun: true } })
    const build = screen.getByRole('region', { name: 'Build' })
    const test = screen.getByRole('region', { name: 'Test' })
    // The open step's editor is in its card, in Build.
    expect(
      within(build).getByRole('link', { name: 'Close' }),
    ).toBeInTheDocument()
    expect(
      within(test).getByText('Test run · nothing is saved'),
    ).toBeInTheDocument()
    expect(
      within(test).getByText(
        /shows what it would do\. Your project is not changed/,
      ),
    ).toBeInTheDocument()
    // The open step is tested from the Test side; nothing runs for real here.
    expect(
      within(test).getByRole('button', {
        name: /Test this step|then this one/,
      }),
    ).toBeInTheDocument()
    expect(
      within(build).queryByRole('button', { name: /Test this step/ }),
    ).toBeNull()
    expect(screen.queryByRole('button', { name: /^Run/ })).toBeNull()
  })

  it('has no on/off switch: that lives in Settings', () => {
    renderIt({ ...emptyDraft(), name: 'Stats', schema: 'recording' })
    expect(screen.queryByText(/starts by itself/i)).toBeNull()
    expect(screen.queryByRole('checkbox', { name: /^(On|Off):/ })).toBeNull()
    expect(screen.queryByText('Turn it on')).toBeNull()
  })
})
