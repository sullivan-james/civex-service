import { describe, expect, it } from 'vitest'
import type {
  FileGroup,
  Layout,
  LevelCheck,
  PathPart,
} from '../../api/fileImports'
import type { Field, Schema } from '../../api/schemas'
import {
  ALL,
  DEFAULT_DUPLICATES,
  buildSpec,
  giveRecord,
  giveValues,
  groupKey,
  notGiven,
  sendFiles,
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
  files: 8,
  readings: types.map((dtype) => ({
    rule: { field: '', dtype, patterns: [`${name}:${dtype}`] },
    examples: ['x', 'y'],
  })),
})
const group = (
  extension: string,
  folder: string,
  ...parts: PathPart[]
): FileGroup => ({
  extension,
  folder,
  text: null,
  example: `s125/20020814_115747/${folder}/x${extension}`,
  samples: 8,
  depth: 3,
  pattern: `/${folder}/`,
  parts,
})
const LAYOUT: Layout = {
  folders: [
    part('Folder 1', 'integer', 'string'),
    part('Folder 2', 'datetime', 'string'),
    part('Folder 3', 'string'),
  ],
  files: [
    group('.wav', 'clips', part('sel', 'integer', 'string')),
    group('.wav', 'traced', part('sel', 'integer', 'string')),
    group('.wav', 'wav file', part('HICEAS', 'integer', 'string')),
    group('.csv', 'contours', part('sel', 'integer', 'string')),
  ],
}
const [CLIP, TRACED, WHOLE, CONTOUR] = LAYOUT.files
const EMPTY: Plan = {
  name: 'Survey',
  folder: '/drive',
  extensions: [],
  folders: [],
  collection: 'ocean',
  texts: [],
  files: {},
  names: {},
  levels: {},
  given: {},
  duplicates: DEFAULT_DUPLICATES,
  keep: 'copy',
}
const send = (plan: Plan, groups: FileGroup[], to: string) => {
  const [kind, field] = to.split('.')
  return sendFiles(plan, groups, { kind, field }, LAYOUT, SCHEMAS)
}
const clips = () => send(EMPTY, [CLIP, TRACED], 'selection.selection_file')

describe('saying where the files go', () => {
  it('says what the folders above and the parts of the name are', () => {
    const plan = clips()
    expect(plan.levels).toEqual({
      0: { kind: 'encounter', field: 'encounter_name' },
      1: { kind: 'recording', field: 'start_time' },
    })
    expect(plan.names.selection).toEqual({
      sel: { kind: 'selection', field: 'selection_number' },
    })
    expect(whyNot(plan, LAYOUT, SCHEMAS)).toBeNull()
    expect(notGiven(plan, 'selection', SCHEMAS)).toEqual([])
  })

  it('does not take a folder every file is in for a record', () => {
    const one = part('Folder 0', 'string')
    const layout = {
      folders: [
        { ...one, readings: [{ ...one.readings[0], examples: ['Drive'] }] },
        ...LAYOUT.folders,
      ],
      files: [{ ...CLIP, depth: 4 }],
    }
    const goes = { kind: 'selection', field: 'selection_file' }
    const { levels } = sendFiles(EMPTY, layout.files, goes, layout, SCHEMAS)
    expect(Object.keys(levels)).toEqual(['1', '2'])
  })

  it('makes one import of several kinds of file', () => {
    const plan = send(
      send(clips(), [WHOLE], 'recording.recording_file'),
      [CONTOUR],
      'selection.contour_file',
    )
    const spec = buildSpec(plan, LAYOUT, SCHEMAS)
    const [whole, contour] = spec.also!
    const read = (rules: typeof spec.rules) =>
      rules.map((r) => [r.field, r.patterns[0]])
    // Two folders that go to one place are one sort of file.
    expect(spec).toMatchObject({
      file_field: 'selection_file',
      extensions: ['.wav'],
      pattern: '/clips/|/traced/',
    })
    expect(read(spec.rules)).toEqual([
      ['encounter.encounter_name', 'Folder 1:string'],
      ['recording.start_time', 'Folder 2:datetime'],
      ['selection_number', 'sel:integer'],
    ])
    expect(whole).toMatchObject({ kind: 'recording', pattern: '/wav file/' })
    expect(read(whole.rules)).toEqual([
      ['encounter.encounter_name', 'Folder 1:string'],
      ['start_time', 'Folder 2:datetime'],
    ])
    // A type that all goes to one place comes from any folder.
    expect(contour).toMatchObject({ extensions: ['.csv'], pattern: null })
  })

  it('leaves out what is sent nowhere', () => {
    const plan = sendFiles(clips(), [TRACED], null, LAYOUT, SCHEMAS)
    expect(Object.keys(plan.files)).toEqual([groupKey(CLIP)])
  })

  it('asks which record the files are in when no folder says', () => {
    const plan = { ...clips(), levels: {} }
    expect(unplaced(plan, LAYOUT, SCHEMAS)).toEqual(['encounter', 'recording'])
    expect(whyNot(plan, LAYOUT, SCHEMAS)).toMatch(/files are in/)
    // The recording is in its encounter already.
    const given = giveRecord({}, 'recording', ALL, 'r1')
    expect(unplaced({ ...plan, given }, LAYOUT, SCHEMAS)).toEqual(['recording'])
    expect(whyNot({ ...plan, given }, LAYOUT, SCHEMAS)).toBeNull()
  })

  it('says why it cannot go on', () => {
    expect(whyNot(EMPTY, LAYOUT, SCHEMAS)).toBe('Choose where the files go.')
    const twice = clips()
    twice.names.selection.sel = { kind: 'selection', field: 'selection_file' }
    expect(whyNot(twice, LAYOUT, SCHEMAS)).toMatch(/same field/)
    const stray = send(EMPTY, [WHOLE], 'recording.recording_file')
    stray.levels[2] = { kind: 'selection', field: 'selection_number' }
    expect(whyNot(stray, LAYOUT, SCHEMAS)).toMatch(/no files go in/)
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
