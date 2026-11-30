import { describe, expect, it } from 'vitest'
import { failedPlace, placesIn } from './editorLanguages'

describe('failedPlace', () => {
  const files = ['find_calls.py', 'src/main.c']
  it('reads a Python traceback', () => {
    const text =
      'Traceback (most recent call last):\n  File "find_calls.py", line 7, in <module>\n    x\nNameError'
    expect(failedPlace(text, files)).toEqual({ file: 'find_calls.py', line: 7 })
  })
  it('reads a compiler error, taking the last place named in a file', () => {
    expect(
      failedPlace(
        'src/main.c:12:5: error: expected ;\nsrc/main.c:20:1: note',
        files,
      ),
    ).toEqual({ file: 'src/main.c', line: 20 })
  })
  it('ignores places in files the workflow does not have', () => {
    expect(failedPlace('/usr/lib/x.py:3: boom', files)).toBeNull()
    expect(placesIn('a.js:3:9')).toEqual([{ file: 'a.js', line: 3 }])
  })
})
