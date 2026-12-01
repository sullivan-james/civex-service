import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { readDraft, writeDraft } from '../../../utils/workflowModel'
import { ComesFrom } from './ComesFrom'

vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: { sources: vi.fn().mockResolvedValue([]) },
}))

// classify-whistles, as the DMS port writes it
const YAML = `name: Classify whistles
record_schema: Selection
steps:
  - id: classify
    context: {classifier: Encounter.classifier}
    lookup:
      model:
        from: Classifiers
        where: {name: "{context.classifier}"}
        file: model
        missing: skip
    run: |
      sh deps.sh
      sh classify.sh
  - id: apply
    plugin: civex.apply@1
`

describe('a step with a lookup and a context', () => {
  const read = readDraft(YAML)
  if (!read.ok) throw new Error(read.problem)

  it('lists them as inputs, with the record’s own fields', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ComesFrom
          step={read.draft.steps[0]}
          index={0}
          content={YAML}
          scripts={{}}
          kind="Selection"
          onChange={() => {}}
        />
      </QueryClientProvider>,
    )
    expect(screen.getByText(/this Selection’s fields/)).toBeInTheDocument()
    expect(screen.getByText('classifier')).toBeInTheDocument()
    expect(screen.getByText(/Encounter.classifier/)).toBeInTheDocument()
    expect(screen.getByText('Classifiers')).toBeInTheDocument()
    expect(screen.queryByText('Uses nothing yet')).toBeNull()
  })

  it('keeps them as written when the draft is written back', () => {
    expect(writeDraft(YAML, read.draft)).toBe(YAML)
  })

  it('never shows a raw reference such as table.table', () => {
    const step = {
      id: 'save',
      plugin: 'civex.save_records@1',
      config: {},
      inputs: { rows: 'table.table' },
      condition: '',
    }
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <ComesFrom
          step={step}
          index={1}
          content={YAML}
          scripts={{}}
          specs={[
            {
              name: 'rows',
              type: 'table',
              required: false,
              description: 'Table to save.',
            },
          ]}
          onChange={() => {}}
        />
      </QueryClientProvider>,
    )
    expect(container.textContent).not.toMatch(/table\.table/)
    expect(container.textContent).toMatch(/Table from Table/i)
  })
})

describe('inputs as slots', () => {
  it('says what each slot holds and offers the rest in groups', async () => {
    const { workflowsApi } = await import('../../../api/workflows')
    vi.mocked(workflowsApi.sources).mockResolvedValue([
      {
        origin: 'record',
        label: 'This record',
        entries: [
          {
            ref: '__record__.title',
            name: 'title',
            kind: 'value',
            preview: 'Dive 4',
            sees: '$CIVEX_IN/title',
            used_by: 0,
            available: true,
            reason: null,
          },
        ],
      },
      {
        origin: 'step',
        step: 1,
        id: 'read_csv',
        state: 'ran',
        entries: [
          {
            ref: 'read_csv.table',
            name: 'table',
            kind: 'table',
            preview: '139 rows · columns a, b',
            sees: '$CIVEX_IN/table.csv',
            used_by: 1,
            available: true,
            reason: null,
          },
        ],
      },
    ])
    const step = {
      id: 'count',
      plugin: 'civex.run@1',
      config: {},
      inputs: { contour: 'read_csv.table' },
      condition: '',
      run: {
        command: 'python count.py',
        image: '',
        setup: [],
        files: [],
        outputs: [],
      },
    }
    const user = userEvent.setup()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ComesFrom
          step={step}
          index={1}
          content={YAML}
          scripts={{}}
          onChange={() => {}}
        />
      </QueryClientProvider>,
    )
    expect(
      await screen.findByText('table from Read csv · 139 rows'),
    ).toBeInTheDocument()
    expect(screen.getByText('contour:')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '+ Add input' }))
    expect(
      screen.getByRole('region', { name: 'From the record' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('region', { name: 'From Read csv' }),
    ).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/CIVEX_IN/)
  })
})
