import { describe, expect, it } from 'vitest'
import type { LevelCheck, PathPart } from '../../api/fileImports'
import type { Field } from '../../api/schemas'
import { ALL, giveValues, readPart, stillNeeds, toKey } from './plan'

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

it('reads a part of a file name as the type of its field', () => {
  const part = (name: string, ...types: string[]): PathPart => ({
    name,
    files: 8,
    readings: types.map((dtype) => ({
      rule: { field: '', dtype, patterns: [dtype] },
      examples: ['x'],
    })),
  })
  const sel = part('sel', 'integer', 'string')
  const label = { name: 'label', type: 'string' } as Field
  const [rule] = readPart([], sel, { field: 'label', is: label })
  expect(rule).toMatchObject({ field: 'label', dtype: 'string', create: false })
  // One made for it takes what it most plainly is; a field is filled once.
  const [made, ...more] = readPart([rule], part('no', 'integer', 'string'), {
    field: 'label',
  })
  expect(made).toMatchObject({ dtype: 'integer', create: true, where: 'no' })
  expect(more).toEqual([])
  expect(readPart([rule], sel, null)).toEqual([])
})
