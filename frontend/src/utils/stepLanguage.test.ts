import { describe, expect, it } from 'vitest'
import { fileOfRunLine } from './stepLanguage'

describe('step code in files', () => {
  it('knows a run line that points at one of the workflow’s files', () => {
    expect(fileOfRunLine('python clean.py', ['clean.py'])).toBe('clean.py')
    expect(fileOfRunLine('python clean.py', [])).toBeNull()
    expect(fileOfRunLine('python clean.py --fast', ['clean.py'])).toBeNull()
  })
})
