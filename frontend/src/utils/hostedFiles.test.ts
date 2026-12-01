import { describe, expect, it } from 'vitest'
import { HOSTED_STATE_TEXT, hostedMessage } from './hostedFiles'

describe('a hosted file kept on devices', () => {
  it('says why when the repo does not take its kind', () => {
    const why =
      'Stays on the device that has it: this repo doesn’t take .raw files'
    expect(hostedMessage('kept', why)).toBe(why)
    expect(hostedMessage('kept')).toBe(HOSTED_STATE_TEXT.kept)
  })
})
