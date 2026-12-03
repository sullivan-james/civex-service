import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import RunPage from './RunPage'

afterEach(() => vi.unstubAllGlobals())

const json = (b: unknown) =>
  new Response(JSON.stringify(b), {
    headers: { 'Content-Type': 'application/json' },
  })

const run = {
  id: 'run-1',
  workflow: 'tidy',
  status: 'completed',
  trigger: 'manual',
  batch_size: 1,
  created_at: '2026-01-01T00:00:00Z',
  started_at: '2026-01-01T00:00:00Z',
  finished_at: '2026-01-01T00:00:05Z',
  duration_seconds: 5,
  error: null,
  log: null,
  url: null,
  started_by: 'ann',
  minutes: 2.5,
  runner_class: 'small',
  can_undo: true,
  may_see_details: true,
  steps: [
    {
      step_id: 'fit',
      status: 'completed',
      duration_seconds: 4,
      records: { success: 117, failed: 2 },
      error: null,
    },
  ],
}

const changes = {
  kinds: [{ kind: 'doc', added: 0, changed: 2, deleted: 0, restored: 0 }],
  fields: [{ field: 'title', label: 'Title', count: 2 }],
  fields_partial: false,
  records: [
    {
      record_id: 'rec-1',
      name: 'First',
      action: 'changed',
      kind: 'doc',
      fields: [{ field: 'title', label: 'Title', before: 'old', after: 'new' }],
      more_fields: 0,
    },
  ],
  more_records: 1,
  total: 2,
}

const revert = (applied: number) => ({
  batch_id: 'b',
  entries: 2,
  applied,
  conflicts: 1,
  same: 0,
  left: 0,
  reasons: [],
  records: 2,
})

function page(fetchMock: ReturnType<typeof vi.fn>, hosted = false) {
  vi.stubGlobal('fetch', fetchMock)
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter initialEntries={['/runs/run-1']}>
        <Routes>
          <Route path="/runs/:id" element={<RunPage hosted={hosted} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const records = {
  rows: [
    {
      job_id: 'j1',
      record_id: 'rec-1',
      name: 'First',
      kind: 'doc',
      status: 'completed',
      seconds: 2,
      error: null,
      summary: 'fitted 3 lines',
      changes: [
        {
          record_id: 'rec-1',
          action: 'changed',
          name: 'First',
          kind: 'doc',
          fields: [
            { field: 'title', label: 'Title', before: 'old', after: 'new' },
          ],
          field_names: ['Title'],
          field_count: 1,
        },
      ],
      more_changes: 0,
    },
    {
      job_id: 'j2',
      record_id: 'rec-2',
      name: 'Second',
      kind: 'doc',
      status: 'failed',
      seconds: 1,
      error: 'no title',
      summary: '',
      changes: [
        {
          record_id: 'rec-2',
          action: 'changed',
          name: 'Second',
          kind: 'doc',
          fields: [],
          field_names: ['Title', 'Body', 'Date', 'Author'],
          field_count: 4,
        },
      ],
      more_changes: 0,
    },
  ],
  total: 2,
  statuses: { completed: 1, failed: 1 },
  changed: 2,
  offset: 0,
  limit: 50,
}

function answer(extra: Record<string, unknown> = {}) {
  return vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
    const url = String(input)
    if (url.includes('/changes')) return json(changes)
    if (url.includes('/records')) return json(records)
    if (url.includes('/steps/fit'))
      return json({
        step_id: 'fit',
        plugin: 'x',
        status: 'success',
        duration_seconds: 1,
        inputs: {
          title: 'old',
          sheet: { file: 'a.csv', size: 1200, type: 'text/csv' },
        },
        outputs: { slope: 0.5 },
        job_id: 'j1',
        record_id: 'rec-1',
        clipped: false,
      })
    if (url.includes('/undo')) return json(revert(2))
    if (url.includes('/artifacts')) return json([])
    if (url.includes('/workflows')) return json([])
    return json({ ...run, ...extra })
  })
}

/** Show the nth row of the run (0 = Summary, then each step). */
const row = async (n: number) =>
  userEvent.click(
    within(await screen.findByRole('navigation', { name: 'Run' })).getAllByRole(
      'button',
    )[n],
  )

describe('RunPage', () => {
  it('says a reason every failed record shares once, not on each row', async () => {
    const same = 'what step "fit" changed was refused'
    const failing = {
      ...records,
      rows: records.rows.map((r, i) => ({
        ...r,
        job_id: `j${i}`,
        status: 'failed',
        error: same,
      })),
      statuses: { failed: 2 },
    }
    const fetcher = answer()
    const base = fetcher.getMockImplementation()!
    fetcher.mockImplementation(async (input, init) =>
      String(input).includes('/records') ? json(failing) : base(input, init),
    )
    page(fetcher, true)
    const changed = await screen.findByLabelText('What changed')
    const note = await within(changed).findByRole('note')
    expect(note).toHaveTextContent(
      `Every record failed for the same reason: ${same}`,
    )
    expect(within(changed).getAllByText(same, { exact: false })).toHaveLength(1)
  })

  it('says what it came to, who started it, what it cost, and each record', async () => {
    page(answer(), true)
    expect(await screen.findByText('Saved 2 records')).toBeInTheDocument()
    expect(screen.getByText('Started by ann')).toBeInTheDocument()
    expect(screen.getByText('2.5 min on runners (small)')).toBeInTheDocument()
    const tiles = screen.getByLabelText('Outcome')
    expect(within(tiles).getByText('Updated').nextSibling).toHaveTextContent(
      '2',
    )
    const changed = screen.getByLabelText('What changed')
    const table = await within(changed).findByRole('region', {
      name: 'Records',
    })
    expect(within(table).getByRole('link', { name: 'First' })).toHaveAttribute(
      'href',
      '/records/rec-1',
    )
    expect(within(table).queryByText('rec-1')).toBeNull()
    expect(within(table).getByText('fitted 3 lines')).toBeInTheDocument()
    expect(within(table).getByText('no title')).toBeInTheDocument()
    await userEvent.click(
      within(table).getByRole('button', { name: '4 fields' }),
    )
    expect(
      within(table).getByText(': Title, Body, Date, Author'),
    ).toBeInTheDocument()
    expect(
      within(changed).getByRole('button', { name: 'Undo this run' }),
    ).toBeInTheDocument()
    await row(1)
    expect(
      within(screen.getByLabelText('Step 1')).getByText(
        /119 records in · 2 failed/,
      ),
    ).toBeInTheDocument()
  })

  it('shows what each step got and gave on a record picked in the table', async () => {
    page(answer({ flow_hours: 6, flow_kept: true }), true)
    const table = await screen.findByRole('region', { name: 'Records' })
    await userEvent.click(within(table).getByText('fitted 3 lines'))
    const step = screen.getByLabelText('Step 1')
    expect(
      await within(step).findByText('Gave on this record'),
    ).toBeInTheDocument()
    expect(
      within(step).getByText('a.csv · 1.2KB · text/csv'),
    ).toBeInTheDocument()
    expect(within(step).getByText(/slope/)).toBeInTheDocument()
  })

  it('says how long step details are kept once they are gone', async () => {
    page(answer({ flow_hours: 6, flow_kept: false }), true)
    await row(1)
    expect(
      await screen.findByText(
        'Step details were removed 6 hours after the run.',
      ),
    ).toBeInTheDocument()
  })

  it('says until when step details are kept', async () => {
    page(
      answer({
        flow_hours: 6,
        flow_kept: true,
        finished_at: '2026-01-02T10:29:00Z',
      }),
      true,
    )
    await row(1)
    expect(
      await screen.findByText(
        /^Step details kept until .*\(6 hours after the run\)\.$/,
      ),
    ).toBeInTheDocument()
  })

  it('links the run it was started again from', async () => {
    page(answer({ rerun_of: 'run-0abcdef1', total: 25 }), true)
    expect(
      await screen.findByText(/Run again by ann on 25 records/),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'run run-0abc' })).toHaveAttribute(
      'href',
      '/runs/run-0abcdef1',
    )
  })

  it('says which version of its workflow it ran', async () => {
    page(answer({ workflow_version: 3 }), true)
    expect(await screen.findByText('Version 3')).toBeInTheDocument()
  })

  it('says what a run here changed, per kind', async () => {
    page(answer())
    const impact = await screen.findByLabelText('What it changed')
    expect(
      await within(impact).findByText('Updated Title on 2 docs'),
    ).toBeInTheDocument()
    await userEvent.click(within(impact).getByRole('button', { name: 'View' }))
    const table = within(impact).getByRole('table', { name: 'Changes to doc' })
    expect(within(table).getByText('old → new')).toBeInTheDocument()
    expect(within(impact).getByText('and 1 more change')).toBeInTheDocument()
  })

  it('undoes the run after saying what it would do', async () => {
    const fetchMock = answer()
    page(fetchMock)
    await userEvent.click(
      await screen.findByRole('button', { name: 'Undo this run' }),
    )
    expect(
      await screen.findByText(/2 records get their old values back/),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox'))
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Undone: 2 changes put back.',
    )
    const post = fetchMock.mock.calls.find(
      ([u, i]) => String(u).includes('/undo') && i?.method === 'POST',
    )
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ force: true })
  })

  it('offers no undo, and no details, when it may not be asked', async () => {
    page(answer({ can_undo: false, may_see_details: false }), true)
    await screen.findByText('Started by ann')
    expect(screen.queryByLabelText('What it changed')).toBeNull()
    expect(screen.queryByLabelText('What changed')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Undo this run' })).toBeNull()
  })

  it('shows what a failed run changed: on a host, the records that went through', async () => {
    page(answer({ status: 'failed', error: 'boom' }), true)
    expect(await screen.findByText('Failed: boom')).toBeInTheDocument()
    expect(await screen.findByLabelText('What changed')).toBeInTheDocument()
  })

  it('offers to set up again when the run stopped in its setup', async () => {
    page(
      answer({
        status: 'failed',
        error: 'setup failed',
        can_rerun: true,
        rerun_options: ['only_failed', 'fresh'],
        steps: [
          {
            step_id: 'fit',
            status: 'failed',
            duration_seconds: 0,
            built: {
              setup: [
                { command: 'apt-get update', reused: true },
                { command: 'pip install nope', seconds: 3, exit_code: 1 },
              ],
              packages: [],
              packages_more: 0,
            },
          },
        ],
      }),
      true,
    )
    expect(
      await screen.findByRole('button', { name: 'Set up again' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull()
    expect(
      screen.queryByRole('button', { name: 'Run again on failed' }),
    ).toBeNull()
  })

  describe('steps', () => {
    const ocean = {
      workflow: 'match',
      steps: [
        {
          step_id: 'files',
          status: 'success',
          duration_seconds: 1,
          records: null,
          error: null,
          log: ['listed 8 files'],
          got: [{ name: 'provided', count: 8 }],
          depends_on: [],
          outputs: { files: ['a.wav'] },
        },
        {
          step_id: 'save-wavs',
          status: 'success',
          duration_seconds: 2,
          records: null,
          error: null,
          got: [{ name: 'files', count: 8 }],
          depends_on: ['files'],
          outputs: {
            created: 8,
            updated: 0,
            skipped: 0,
            records_saved: [{ id: 'rec-9', action: 'created' }],
          },
          saved: {
            created: 8,
            updated: 0,
            unchanged: 0,
            not_saved: 0,
            not_for_step: 0,
            unit: 'file',
          },
          problems: [],
        },
        {
          step_id: 'save-ctr',
          status: 'success',
          duration_seconds: 1,
          records: null,
          error: null,
          log: ['secret raw line'],
          got: [{ name: 'files', count: 8 }],
          depends_on: ['files'],
          outputs: { created: 0, updated: 0, skipped: 2 },
          saved: {
            created: 0,
            updated: 0,
            unchanged: 0,
            not_saved: 2,
            not_for_step: 6,
            unit: 'file',
          },
          problems: [
            {
              reason: 'no name matched `sel_(\\d+)\\.ctr$`',
              count: 2,
              examples: ['x_sel_01.ctr'],
            },
          ],
        },
      ],
    }

    it('shows each step as a card: what it got, from where, and what it saved', async () => {
      page(answer(ocean))
      await row(1)
      const first = await screen.findByLabelText('Step 1')
      expect(
        within(first).getByText('8 files from the upload'),
      ).toBeInTheDocument()
      await row(2)
      const second = screen.getByLabelText('Step 2')
      expect(
        within(second).getByText(/8 files from step 1/),
      ).toBeInTheDocument()
      expect(within(second).getByLabelText('Proposed')).toHaveTextContent(
        'Proposed: 8 new',
      )
      expect(
        within(second).getByRole('link', { name: /rec-9/ }),
      ).toHaveAttribute('href', '/records/rec-9')
    })

    it('groups why files were not saved, and shows the log', async () => {
      page(answer(ocean))
      await row(3)
      const third = await screen.findByLabelText('Step 3')
      expect(within(third).getByLabelText('Proposed')).toHaveTextContent(
        '2 not saved · 6 files not for this step',
      )
      const why = within(third).getByLabelText('Not saved')
      expect(why).toHaveTextContent('2 files not saved:')
      expect(why).toHaveTextContent('x_sel_01.ctr… and 1 more')
      expect(within(third).getByLabelText('Problems')).toBeInTheDocument()
      expect(
        within(within(third).getByLabelText('Log')).getByText(
          'secret raw line',
        ),
      ).toBeVisible()
      await row(2)
      expect(
        within(screen.getByLabelText('Step 2')).queryByLabelText('Problems'),
      ).toBeNull()
    })

    it('says a run that left files out finished with problems', async () => {
      page(answer({ ...ocean, warning_count: 1 }))
      expect(
        await screen.findByText(/Finished with problems/),
      ).toBeInTheDocument()
    })

    it('hides what a step saved and why when details may not be seen', async () => {
      page(answer({ ...ocean, may_see_details: false }), true)
      await row(3)
      await screen.findByLabelText('Step 3')
      expect(screen.queryByLabelText('Not saved')).toBeNull()
      await row(2)
      await screen.findByLabelText('Step 2')
      expect(screen.queryByRole('link', { name: /rec-9/ })).toBeNull()
    })

    it('says what each step does, in the builder’s words', async () => {
      const yaml = [
        'name: match',
        'record_schema: recording',
        'steps:',
        '  - id: files',
        '    plugin: civex.files@1',
        '    config: {source: run}',
        '  - id: save-wavs',
        '    plugin: civex.save_records@1',
        '    inputs: {files: files.files}',
        "    config: {schema: selection, filename_pattern: 'sel_(\\d+)\\.wav$'}",
        '  - id: save-ctr',
        '    plugin: civex.save_records@1',
        '    inputs: {files: files.files}',
        "    config: {schema: selection, filename_pattern: 'sel_(\\d+)\\.ctr$'}",
      ].join('\n')
      const io = (name: string, type = 'list') => ({
        name,
        type,
        required: true,
        description: '',
      })
      const plugins = [
        {
          id: 'civex.files@1',
          name: 'Files',
          description: 'Takes files',
          category: 'files',
          capabilities: [],
          inputs: [],
          outputs: [io('files')],
          config_schema: { properties: { source: { type: 'string' } } },
        },
        {
          id: 'civex.save_records@1',
          name: 'Save records',
          description: 'Saves records',
          category: 'records',
          capabilities: ['create_record'],
          inputs: [io('files')],
          outputs: [
            io('created', 'number'),
            { ...io('not_saved'), detail: true },
          ],
          config_schema: {
            properties: { schema: { type: 'string' } },
            'x-civex-says': 'Saves {files} as {schema}',
          },
        },
      ]
      const base = answer({ ...ocean, workflow: 'match' })
      page(
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          const url = String(input)
          if (url.includes('/workflows/match'))
            return json({ name: 'match', stem: 'match', content: yaml })
          if (url.endsWith('/workflows'))
            return json([{ name: 'match', stem: 'match' }])
          if (url.endsWith('/steps')) return json(plugins)
          if (url.endsWith('/schemas') || url.endsWith('/collections'))
            return json([])
          return base(input, init)
        }),
      )
      await row(2)
      const second = await screen.findByLabelText('Step 2')
      await within(second).findByText(/^Saves/)
      expect(
        within(second).getByText(/8 files from step 1/),
      ).toBeInTheDocument()
      expect(screen.queryByText(/\bwould\b/)).toBeNull()
      expect(screen.queryByText(/^test$/)).toBeNull()
    })
  })
})
