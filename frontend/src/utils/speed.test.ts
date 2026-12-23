import { describe, expect, it } from 'vitest'
import { createSpeed } from './speed'

describe('createSpeed', () => {
  it('says nothing until there is enough to go by', () => {
    const speed = createSpeed()
    expect(speed(0, 0, 1000)).toEqual({ rate: 0, eta: null })
    expect(speed(10, 500, 1000)).toEqual({ rate: 0, eta: null })
    expect(speed(1000, 500, 1000)).toEqual({ rate: 500, eta: 1 })
  })

  it('counts a quiet spell as time, and falls to nothing in one', () => {
    const speed = createSpeed()
    speed(0, 0, 100_000)
    speed(60_000, 0, 100_000)
    expect(speed(60_001, 60_000, 100_000).rate).toBeLessThan(1001)
    speed(80_000, 60_000, 100_000)
    expect(speed(96_000, 60_000, 100_000)).toEqual({ rate: 0, eta: null })
  })
})
