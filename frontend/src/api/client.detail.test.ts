import { describe, expect, it } from 'vitest'
import { ApiError, detailText, stepProblems } from './client'

describe('what an error answer says', () => {
  it('is the text when the detail is text', () => {
    expect(new ApiError('No such workflow', 404).message).toBe(
      'No such workflow',
    )
  })

  it('is each step’s message for a workflow’s problems', () => {
    const detail = [
      { step: 'compute', message: "Step 'compute' uses plugin 'x'" },
      { step: null, message: 'The name is taken' },
    ]
    expect(new ApiError(detail, 422).message).toBe(
      "Step 'compute' uses plugin 'x'\nThe name is taken",
    )
    expect(stepProblems(detail)).toEqual({
      compute: "Step 'compute' uses plugin 'x'",
    })
  })

  it('names the field for a request that did not fit', () => {
    expect(
      detailText(
        [
          {
            loc: ['body', 'record_ids'],
            msg: 'Field required',
            type: 'missing',
          },
        ],
        422,
      ),
    ).toBe('record_ids: Field required')
  })

  it('is never a bare status code', () => {
    expect(detailText(undefined, 422)).not.toMatch(/422|HTTP/)
    expect(detailText({ message: 'Too many at once' }, 429)).toBe(
      'Too many at once',
    )
    expect(detailText(null, 502)).toMatch(/Try again/)
  })
})
