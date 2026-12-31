import { describe, expect, it } from 'vitest'
import type { FolderGroup, FolderItem, Tree } from '../../api/fileImports'
import type { Field, Schema } from '../../api/schemas'
import { EMPTY } from './plan'
import {
  FOLDER,
  madeChoice,
  notGiven,
  optionsFor,
  partsOf,
  say,
  valueOf,
} from './tree'

const field = (
  name: string,
  type: string,
  required = false,
  restrictions: Record<string, unknown> = {},
) => ({ id: name, name, type, required, label: null, restrictions }) as Field
const kind = (name: string, parent: string | null, fields: Field[]) =>
  ({ id: name, name, label: null, parent_id: parent, fields }) as Schema

const SCHEMAS = [
  kind('species', null, [field('latin', 'string', true)]),
  kind('encounter', null, [
    field('name', 'string', true),
    field('area', 'string', false, { choices: ['North', 'South'] }),
    field('species', 'reference', true, { schema: 'species' }),
  ]),
  kind('recording', 'encounter', [
    field('start', 'datetime', true, {
      from_filename: { field: 'audio', pattern: 'YYYYMMDD' },
    }),
    field('audio', 'file', false, { accept: '.wav' }),
    field('table', 'file', false, { accept: '.csv,.txt' }),
  ]),
  kind('selection', 'recording', [
    field('clip', 'file', false, { accept: '.wav' }),
  ]),
]
const NAMING = {
  species: 'latin',
  encounter: 'name',
  recording: 'start',
}

const item = (name: string, more: Partial<FolderItem> = {}): FolderItem => ({
  name,
  file: false,
  row: null,
  types: ['.wav'],
  reads: [],
  folders: 1,
  files: 1,
  records: 0,
  over: 0,
  other: 0,
  ...more,
})
const group = (more: Partial<FolderGroup> = {}): FolderGroup => ({
  key: '',
  within: [],
  named: [],
  items: [],
  more: 0,
  taken: 0,
  types: [],
  rows: [],
  read: [],
  ...more,
})
const offered = (g: FolderGroup, ...items: FolderItem[]) =>
  optionsFor(g, items, SCHEMAS, NAMING).map((o) => `${o.head}: ${o.label}`)

describe('what a menu offers', () => {
  it('names the exact field of every choice', () => {
    expect(offered(group(), item('s125'))).toEqual([
      'Each folder is a: Encounter, by Name',
      'The name is a detail of what is inside: Encounter: Area (not one of its choices)',
      'The name is a detail of what is inside: Encounter: Species',
      'Each file is a: Recording, in Audio',
      'Each file is a: Selection, in Clip',
      'Neither: Just a folder',
      'Neither: Skip',
    ])
  })

  it('offers only what the name reads as', () => {
    expect(offered(group(), item('North'))).toContain(
      'The name is a detail of what is inside: Encounter: Area',
    )
    expect(
      offered(group(), item('20020814', { reads: ['date', 'datetime'] })),
    ).toContain('Each folder is a: Recording, by Start')
  })

  it('takes files in the record they are in, by their type', () => {
    const inside = group({
      within: ['encounter.name', 'recording.start'],
      named: ['encounter', 'recording'],
    })
    expect(offered(inside, item('tables', { types: ['.csv'] }))).toEqual([
      'The files go in: Recording: Table',
      'Neither: Just a folder',
      'Neither: Skip',
    ])
    const loose = item('.wav', { file: true })
    expect(offered(inside, loose)).toEqual([
      'The files go in: Recording: Audio',
      'Each file is a: Selection, in Clip',
      'Neither: Skip',
    ])
  })

  it('offers again what the import makes', () => {
    const made = madeChoice({
      goes: 'file',
      kind: 'encounter',
      name: 'Site map',
    })
    const tree: Tree = {
      '': [{ how: 'name', match: 'a', file: false, parts: [made] }],
    }
    const map = optionsFor(
      group(),
      [item('b', { types: ['.jpg'] })],
      SCHEMAS,
      NAMING,
      tree,
    ).find((o) => o.label.includes('Site map'))
    expect(map?.choice).toEqual(made)
    expect(madeChoice({ goes: 'file', kind: '', name: 'Photo' })).toMatchObject(
      {
        kind: 'photo',
        field: 'file',
        kind_label: 'Photo',
      },
    )
  })
})

describe('saying what a folder is', () => {
  const choice = (label: string) =>
    optionsFor(group(), [item('North')], SCHEMAS, NAMING).find((o) =>
      o.label.endsWith(label),
    )!.choice
  const row = (...parts: Tree[string][number]['parts']) => ({
    how: 'all' as const,
    match: '',
    file: false,
    parts,
  })

  it('keeps what was said inside when it becomes something else', () => {
    let tree = say({}, '', row(choice('Area')))
    tree = say(tree, 'encounter.area', row(FOLDER))
    tree = say(tree, 'encounter.area/in', row(choice('by Name')))
    tree = say(tree, '', row(choice('Species')))
    expect(valueOf(tree['encounter.species'][0].parts[0])).toBe('folder')
    expect(valueOf(tree['encounter.species/in'][0].parts[0])).toBe(
      'field encounter.name',
    )
    expect(tree['']).toHaveLength(1)
    expect(say(tree, '', row())['']).toEqual([])
  })

  it('knows what is still to be given', () => {
    const [, encounter, recording] = SCHEMAS
    const tree = say({}, '', row(choice('by Name')))
    const names = (s: Schema, t: Tree) =>
      notGiven({ ...EMPTY, tree: t }, s).map((f) => f.name)
    expect(names(encounter, tree)).toEqual(['species'])
    expect(names(recording, tree)).toEqual(['start'])
    // Its audio's name says when it starts.
    const audio = { goes: 'file' as const, kind: 'recording', field: 'audio' }
    expect(names(recording, say(tree, 'x', row(audio)))).toEqual([])
  })
})

it('counts the parts of a pattern', () => {
  expect(
    ['wav*', '{1}_{2}', '/s(\\d+)_(?:a|b)_(?P<x>.)/', '/(/'].map(partsOf),
  ).toEqual([1, 2, 2, null])
})
