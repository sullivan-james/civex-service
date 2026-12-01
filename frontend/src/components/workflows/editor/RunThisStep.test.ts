import { describe, expect, it } from 'vitest'
import type { TrialResult } from '../../../api/workflows'
import { failedLine } from './RunThisStep'

const failed = (message: string) =>
  ({ error: { message } }) as unknown as TrialResult

describe('failedLine', () => {
  it('reads the line a run names', () => {
    expect(
      failedLine(failed("step 'a' exited with 1: (at line 3 of the commands)")),
    ).toBe(3)
  })
  it('is null when none is named', () => {
    expect(failedLine(failed('boom'))).toBeNull()
    expect(failedLine(null)).toBeNull()
  })
})
