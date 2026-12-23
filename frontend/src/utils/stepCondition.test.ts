import { describe, expect, it } from 'vitest'
import { readCondition, writeCondition } from './stepCondition'

describe('step conditions', () => {
  it.each([
    ['ok', { ref: 'ok', op: 'set', value: '' }],
    ['not ok', { ref: 'ok', op: 'unset', value: '' }],
    ['rows > 0', { ref: 'rows', op: '>', value: '0' }],
    ["value == 'x y'", { ref: 'value', op: '==', value: 'x y' }],
  ])('reads %s', (expr, want) => {
    expect(readCondition(expr)).toEqual(want)
  })

  it('leaves what is not one test alone', () => {
    expect(readCondition('a and b')).toBeNull()
    expect(readCondition('a == b')).toBeNull()
  })

  it('writes Python literals', () => {
    expect(writeCondition({ ref: 'a', op: '==', value: 'yes' })).toBe(
      'a == "yes"',
    )
    expect(writeCondition({ ref: 'a', op: '!=', value: 'true' })).toBe(
      'a != True',
    )
    expect(writeCondition({ ref: 'a', op: '>', value: '2.5' })).toBe('a > 2.5')
    expect(writeCondition({ ref: 'a', op: 'unset', value: '' })).toBe('not a')
  })
})
