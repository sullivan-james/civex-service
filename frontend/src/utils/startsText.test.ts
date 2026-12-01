import { describe, expect, it } from 'vitest'
import type { Schema } from '../api/schemas'
import { startLine, startsText } from './startsText'

const schemas = [
  {
    name: 'Selection',
    label: null,
    fields: [{ name: 'contour_file', label: 'Contour File' }],
  },
] as unknown as Schema[]

describe('startsText', () => {
  it('says which workflow it follows', () => {
    expect(startLine('after Import succeeds')).toBe('After Import succeeds')
    expect(startLine('after Clean up finishes')).toBe('After Clean up finishes')
  })

  it('says by hand when nothing starts it', () => {
    expect(startsText([])).toEqual(['When you start it'])
  })

  it('names the kind and the fields by their labels', () => {
    expect(
      startLine('record_updated on Selection (contour_file)', schemas),
    ).toBe('When a Selection’s Contour File changes')
    expect(startLine('record_created on Encounter')).toBe(
      'When an Encounter is added',
    )
  })

  it('counts the fields when there are many', () => {
    expect(startLine('record_updated on Selection (a, b, c, d)', schemas)).toBe(
      'When any of 4 fields of a Selection changes',
    )
  })

  it('reads a schedule and leaves what it cannot read', () => {
    expect(startLine('schedule 0 2 * * *')).toBe('On a schedule')
    expect(startLine('something else')).toBe('something else')
  })
})
