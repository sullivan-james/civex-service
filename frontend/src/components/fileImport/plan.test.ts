import { describe, expect, it } from 'vitest'
import type { Schema } from '../../api/schemas'
import {
  DEFAULT_DUPLICATES,
  aboutTime,
  buildSpec,
  fileFields,
  toKey,
  whyNot,
  type Plan,
} from './plan'

const plan: Plan = {
  name: ' Survey ',
  folder: '/mnt/drive',
  extensions: ['.tif'],
  folders: [],
  collection: 'photos',
  kind: 'photo',
  kindLabel: null,
  fileField: 'image',
  newFileField: false,
  rows: [
    {
      rule: { field: 'site', dtype: 'string', patterns: ['^site_(\\w+)/'] },
      keep: true,
      examples: ['A'],
    },
    {
      rule: { field: 'cam', dtype: 'integer', patterns: ['cam(\\d+)'] },
      keep: false,
      examples: [2],
    },
  ],
  duplicates: DEFAULT_DUPLICATES,
  keep: 'copy',
}

const schema = {
  name: 'photo',
  fields: [
    { name: 'site', type: 'string' },
    { name: 'image', type: 'file' },
    { name: 'more', type: 'file_list' },
  ],
} as unknown as Schema

describe('plan', () => {
  it('builds the import: kept rules only, made when the kind lacks them', () => {
    const spec = buildSpec(plan, schema)
    expect(spec.name).toBe('Survey')
    expect(spec.rules.map((r) => [r.field, r.create])).toEqual([
      ['site', false],
    ])
    expect(spec.keep).toBe('copy')
    expect(spec.new_collection).toBe(false)
    expect(spec.last_folder).toBe('/mnt/drive')
    const fresh = buildSpec(plan, undefined)
    expect(fresh.rules[0].create).toBe(true)
    expect(buildSpec({ ...plan, keep: 'track' }, schema).keep).toBe('track')
  })

  it('says what is missing', () => {
    expect(whyNot(plan)).toBeNull()
    expect(whyNot({ ...plan, collection: '' })).toMatch(/collection/)
    expect(
      whyNot({
        ...plan,
        rows: [plan.rows[0], { ...plan.rows[0], keep: true }],
      }),
    ).toMatch(/same name/)
    expect(whyNot({ ...plan, fileField: 'site' })).toMatch(/holds the file/)
  })

  it('reads file fields and keys', () => {
    expect(fileFields(schema)).toEqual(['image', 'more'])
    expect(toKey(' Date taken ')).toBe('date_taken')
    expect(toKey('3rd')).toBe('_3rd')
  })

  it('says a time in a unit a person would', () => {
    expect(aboutTime(30)).toBe('30 seconds')
    expect(aboutTime(600)).toBe('10 minutes')
    expect(aboutTime(7 * 3600)).toBe('7.0 hours')
    expect(aboutTime(3 * 86400)).toBe('3.0 days')
  })
})
