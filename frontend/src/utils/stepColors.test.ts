import { describe, expect, it } from 'vitest'
import { HUES, NEUTRAL, contrast } from './stepColors'

describe('the step colours', () => {
  it('have text that meets AA on its tint, in light and dark', () => {
    for (const [i, h] of [...HUES, NEUTRAL].entries())
      for (const mode of [0, 1] as const)
        expect(
          contrast(h.fg[mode], h.bg[mode]),
          `hue ${i} ${mode ? 'dark' : 'light'}`,
        ).toBeGreaterThanOrEqual(4.5)
  })

  it('are eight distinct hues', () => {
    expect(new Set(HUES.map((h) => h.edge[0])).size).toBe(8)
  })
})
