import { describe, expect, it } from 'vitest'
import type { Layout, LevelCheck, PathPart } from '../../api/fileImports'
import type { Field, Schema } from '../../api/schemas'
import {
  ALL,
  DEFAULT_DUPLICATES,
  buildSpec,
  chooseKind,
  giveRecord,
  giveValues,
  shapeKey,
  stillNeeds,
  toKey,
  unplaced,
  whyNot,
  type Plan,
} from './plan'

const field = (name: string, type: string, required = false) =>
  ({ id: name, name, type, required, label: null, restrictions: {} }) as Field
const kind = (name: string, parent: string | null, fields: Field[]) =>
  ({ id: name, name, label: null, parent_id: parent, fields }) as Schema

const SCHEMAS = [
  kind('encounter', null, [
    field('encounter_name', 'string', true),
    field('location', 'string', true),
  ]),
  kind('recording', 'encounter', [
    field('start_time', 'datetime', true),
    field('recording_file', 'file'),
  ]),
  kind('selection', 'recording', [
    field('selection_number', 'integer', true),
    field('selection_file', 'file'),
    field('contour_file', 'file'),
  ]),
]

const part = (name: string, ...types: string[]): PathPart => ({
  name,
  readings: types.map((dtype) => ({
    rule: { field: '', dtype, patterns: [`${name}:${dtype}`] },
    examples: ['x'],
  })),
})
const LAYOUT: Layout = {
  folders: [
    part('Folder 1', 'integer', 'string'),
    part('Folder 2', 'datetime', 'string'),
    part('Folder 3', 'string'),
  ],
  files: [
    {
      shape: 'sel_*_<date>.wav',
      example: 's125/20020814_115747/clips/sel_01_20020814_115747.wav',
      samples: 8,
      extension: '.wav',
      depth: 3,
      pattern: '.',
      parts: [part('sel', 'integer', 'string'), part('datetime', 'datetime')],
    },
    {
      shape: 'HICEAS*.wav',
      example: 's125/20020814_115747/wav file/HICEAS020814.wav',
      samples: 2,
      extension: '.wav',
      depth: 3,
      pattern: '.',
      parts: [part('HICEAS', 'integer', 'string')],
    },
  ],
}
const [CLIP, WHOLE] = LAYOUT.files
const EMPTY: Plan = {
  name: 'Survey',
  folder: '/drive',
  extensions: [],
  folders: [],
  collection: 'ocean',
  files: {},
  levels: {},
  given: {},
  duplicates: DEFAULT_DUPLICATES,
  keep: 'copy',
}
const pick = (plan: Plan, shape: typeof CLIP, k: string) =>
  chooseKind(plan, shape, k, LAYOUT, SCHEMAS)

describe('choosing what the files are', () => {
  it('says what the folders above and the parts of the name are', () => {
    const plan = pick(EMPTY, CLIP, 'selection')
    expect(plan.levels).toEqual({
      0: { kind: 'encounter', field: 'encounter_name' },
      1: { kind: 'recording', field: 'start_time' },
    })
    expect(plan.files[shapeKey(CLIP)]).toMatchObject({
      field: 'selection_file',
      parts: { 0: { kind: 'selection', field: 'selection_number' } },
    })
    expect(whyNot(plan, LAYOUT, SCHEMAS)).toBeNull()
  })

  it('makes one import of several kinds of file', () => {
    const plan = pick(pick(EMPTY, CLIP, 'selection'), WHOLE, 'recording')
    const spec = buildSpec(plan, LAYOUT, SCHEMAS)
    const read = (rules: typeof spec.rules) =>
      rules.map((r) => [r.field, r.patterns[0]])
    expect(spec).toMatchObject({
      kind: 'selection',
      file_field: 'selection_file',
    })
    expect(read(spec.rules)).toEqual([
      ['encounter.encounter_name', 'Folder 1:string'],
      ['recording.start_time', 'Folder 2:datetime'],
      ['selection_number', 'sel:integer'],
    ])
    expect(spec.also).toHaveLength(1)
    expect(spec.also![0]).toMatchObject({
      kind: 'recording',
      file_field: 'recording_file',
    })
    expect(read(spec.also![0].rules)).toEqual([
      ['encounter.encounter_name', 'Folder 1:string'],
      ['start_time', 'Folder 2:datetime'],
    ])
  })

  it('asks which record the files are in when no folder says', () => {
    const plan = { ...pick(EMPTY, CLIP, 'selection'), levels: {} }
    expect(unplaced(plan, LAYOUT, SCHEMAS)).toEqual(['encounter', 'recording'])
    expect(whyNot(plan, LAYOUT, SCHEMAS)).toMatch(/files are in/)
    // The recording is in its encounter already.
    const given = giveRecord({}, 'recording', ALL, 'r1')
    expect(unplaced({ ...plan, given }, LAYOUT, SCHEMAS)).toEqual(['recording'])
    expect(whyNot({ ...plan, given }, LAYOUT, SCHEMAS)).toBeNull()
  })

  it('says why it cannot go on', () => {
    expect(whyNot(EMPTY, LAYOUT, SCHEMAS)).toBe('Choose what the files are.')
    const plan = pick(EMPTY, CLIP, 'selection')
    plan.files[shapeKey(CLIP)].parts[1] = {
      kind: 'selection',
      field: 'selection_number',
    }
    expect(whyNot(plan, LAYOUT, SCHEMAS)).toMatch(/same field/)
  })
})

describe('what new records need', () => {
  const level: LevelCheck = {
    kind: 'encounter',
    new: 2,
    there: 0,
    records: [],
    needs: ['location'],
  }

  it('is set for all of them, or for some', () => {
    const some = giveValues({}, 'encounter', ['a'], { location: 'Kauai' })
    expect(stillNeeds(level, 'a', some)).toEqual([])
    expect(stillNeeds(level, 'b', some)).toEqual(['location'])
    const all = giveValues(some, 'encounter', [ALL], { location: 'Oahu' })
    expect(stillNeeds(level, 'b', all)).toEqual([])
    expect(all.encounter.a.values).toEqual({})
  })
})

it('makes keys', () => {
  expect(toKey(' Cam No. 2 ')).toBe('cam_no_2')
  expect(toKey('2024')).toBe('_2024')
})
