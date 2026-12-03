import { describe, expect, it } from 'vitest'
import { beforeText, runnerTime } from './stepBuilt'

describe('step times', () => {
  it('says the wait for a runner and the getting ready apart', () => {
    expect(beforeText({ waited_seconds: 40, prepared_seconds: 12 })).toBe(
      'waited 40s for a runner · prepared in 12s',
    )
    expect(beforeText({ waited_seconds: 0.2 })).toBe('')
  })

  it('gives runner time in seconds under a minute', () => {
    expect(runnerTime(0.015)).toBe('0.9 s')
    expect(runnerTime(2.5)).toBe('2.5 min')
  })
})
