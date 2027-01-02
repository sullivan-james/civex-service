import { expect, it } from 'vitest'
import { visibleText } from './visibleText'

it('writes out what would hide or reorder a command', () => {
  expect(visibleText('echo ok\r\u202Erm\u200B\u001B[2K')).toBe(
    'echo ok\\u{000d}\\u{202e}rm\\u{200b}\\u{001b}[2K',
  )
  expect(visibleText('a\n\tb é 漢')).toBe('a\n\tb é 漢')
})
