import { useState } from 'react'
import { beforeEach, expect, it, vi, type MockInstance } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  fileImportsApi,
  type FileImportSpec,
  type FolderItem,
  type Look,
} from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { Providers } from '../../test/render'
import { HoldsStep } from './HoldsStep'
import { EMPTY, type Plan } from './plan'

const kind = (name: string, fields: [string, string, object?][]) =>
  ({
    id: name,
    name,
    label: null,
    parent_id: null,
    fields: fields.map(([f, type, restrictions = {}]) => ({
      id: f,
      name: f,
      type,
      label: null,
      required: false,
      restrictions,
    })),
  }) as unknown as Schema
const SCHEMAS = [
  kind('species', [['latin', 'string']]),
  kind('site', [
    ['name', 'string'],
    ['species', 'reference', { schema: 'species' }],
    ['photos', 'file_list'],
  ]),
]

/** What the server says of six folders of photos: nothing said, each a row. */
function answer(spec: FileImportSpec, names: string[]): Look {
  const rows = spec.tree?.[''] ?? []
  const of = (name: string) => {
    const own = rows.findIndex((r) => r.how === 'name' && r.match === name)
    return own >= 0 ? own : rows.findIndex((r) => r.how === 'all')
  }
  const items: FolderItem[] = names.map((name) => ({
    name,
    file: false,
    row: of(name) < 0 ? null : of(name),
    types: ['.jpg'],
    reads: [],
    folders: 1,
    files: 2,
    records: 1,
    over: 0,
    other: 0,
  }))
  const said = spec.links?.['site.species'] ?? {}
  const refs = items.filter(
    (i) => i.row !== null && rows[i.row].parts[0]?.field === 'species',
  )
  return {
    found: {
      groups: [
        {
          key: '',
          within: [],
          named: [],
          items,
          more: 0,
          taken: 0,
          types: ['.jpg'],
          rows: rows.map((_, at) => ({
            folders: items.filter((i) => i.row === at).length,
            files: 0,
            records: items.filter((i) => i.row === at).length,
            over: 0,
            other: 0,
          })),
          read: rows.map((r) => r.parts.map(() => [])),
        },
      ],
      placed: 0,
      skipped: 0,
      open: items.filter((i) => i.row === null).length * 2,
      records: [],
      counts: {},
    },
    names: {},
    read: {},
    links: refs.length
      ? {
          'site.species': Object.fromEntries(
            refs.map((i) => [i.name, said[i.name] ?? null]),
          ),
        }
      : {},
    unplaced: [],
    naming: { site: 'name', species: 'latin' },
    whole: true,
  }
}

let last: Plan
let view: MockInstance<typeof fileImportsApi.view>
function Host({ onPlan }: { onPlan: (p: Plan) => void }) {
  const [plan, setPlan] = useState<Plan>({ ...EMPTY, collection: 'wild' })
  return (
    <Providers>
      <HoldsStep
        scan="s1"
        types={['.jpg', '.csv']}
        plan={plan}
        onPlan={(p) => {
          setPlan(p)
          onPlan(p)
        }}
        collections={['wild']}
        schemas={SCHEMAS}
        error={null}
        onBack={() => {}}
        onNext={() => {}}
      />
    </Providers>
  )
}

const show = (names: string[]) => {
  vi.spyOn(fileImportsApi, 'look').mockImplementation(async (_, spec) =>
    answer(spec, names),
  )
  view = vi.spyOn(fileImportsApi, 'view').mockResolvedValue({
    lines: [],
    files: 0,
    goes: { open: 12 },
  })
  render(<Host onPlan={(p) => (last = p)} />)
}
beforeEach(() => vi.restoreAllMocks())

it('asks about many folders together, then says what they make', async () => {
  const user = userEvent.setup()
  show(['a', 'b', 'c', 'd', 'e', 'f'])
  const menu = await screen.findByLabelText('What every other folder is')
  expect(screen.queryByLabelText('What a is')).toBeNull()
  expect(screen.getByText('12 files still to place')).toBeVisible()
  await user.selectOptions(menu, 'Site, by Name')
  expect(await screen.findByText('6 sites')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Show all 6 names' }))
  await user.selectOptions(screen.getByLabelText('What a is'), 'Skip')
  await waitFor(() =>
    expect(last.tree?.[''].map((r) => [r.how, r.parts[0]?.goes])).toEqual([
      ['all', 'field'],
      ['name', 'skip'],
    ]),
  )
})

it('asks which record a name is, once, and remembers it', async () => {
  const user = userEvent.setup()
  show(['Steno'])
  await user.selectOptions(
    await screen.findByLabelText('What Steno is'),
    'Site: Species',
  )
  expect(await screen.findByText('Which species is Steno?')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Make it new' }))
  expect(await screen.findByText('New: Steno')).toBeVisible()
  expect(last.links).toEqual({ 'site.species': { Steno: { new: true } } })
})

it('matches names by a pattern, each part its own meaning', async () => {
  const user = userEvent.setup()
  show(['s1_x', 's2_y'])
  await user.click(
    await screen.findByRole('button', { name: 'Rule for folders' }),
  )
  await user.type(await screen.findByLabelText('Pattern'), '{{1}_{{2}')
  await user.selectOptions(
    await screen.findByLabelText('What part 1 is'),
    'Site, by Name',
  )
  const second = screen.getByLabelText('What part 2 is')
  expect(within(second).queryByText('Skip')).toBeNull()
  expect(last.tree?.['']).toMatchObject([
    { how: 'pattern', match: '{1}_{2}', parts: [{ field: 'name' }, null] },
  ])
})

it('sets many ticked folders at once, or makes one rule of them', async () => {
  const user = userEvent.setup()
  show(['all wav clips', 'only Wav clips', 'maps'])
  await user.click(await screen.findByLabelText('Choose all wav clips'))
  await user.click(screen.getByLabelText('Choose only Wav clips'))
  await user.selectOptions(
    screen.getByLabelText('What the chosen folders are'),
    'Skip',
  )
  expect(last.tree?.[''].map((r) => [r.match, r.parts[0]?.goes])).toEqual([
    ['all wav clips', 'skip'],
    ['only Wav clips', 'skip'],
  ])
  await user.click(screen.getByLabelText('Choose all wav clips'))
  await user.click(screen.getByLabelText('Choose only Wav clips'))
  await user.click(screen.getByRole('button', { name: 'Make a rule of them' }))
  expect(last.tree?.['']).toMatchObject([
    { how: 'pattern', match: '* wav clips', file: false },
  ])
})

it('takes files by how they are called, and shows them in the folder', async () => {
  const user = userEvent.setup()
  show(['a', 'b'])
  await user.click(
    await screen.findByRole('button', { name: 'Rule for files' }),
  )
  await user.click(await screen.findByRole('button', { name: '*.jpg' }))
  await user.selectOptions(
    await screen.findByLabelText('What the files called *.jpg are'),
    'Site, in Photos',
  )
  expect(last.tree?.['']).toMatchObject([
    {
      how: 'pattern',
      file: true,
      match: '*.jpg',
      parts: [{ field: 'photos' }],
    },
  ])
  await user.click(screen.getByRole('button', { name: '0 files' }))
  await waitFor(() => expect(view.mock.lastCall?.[3]).toBe('row:0:'))
})
