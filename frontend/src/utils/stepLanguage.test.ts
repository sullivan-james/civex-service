import { describe, expect, it } from 'vitest'
import {
  fileFor,
  fileOfRunLine,
  inlineWarning,
  languageById,
  languageOfImage,
  looksLike,
  runLine,
} from './stepLanguage'
import { ENVIRONMENTS } from './workflowEnvironments'

describe('step code in files', () => {
  it('takes the language from the environment, shell with none', () => {
    expect(languageOfImage(ENVIRONMENTS[0].image).id).toBe('python')
    expect(languageOfImage(ENVIRONMENTS[2].image).id).toBe('r')
    expect(languageOfImage(ENVIRONMENTS[3].image).id).toBe('node')
    expect(languageOfImage(ENVIRONMENTS[1].image).id).toBe('java')
    expect(languageOfImage('').id).toBe('shell')
  })
  it('names the file after the step and the line that runs it', () => {
    expect(fileFor('clean', languageById('python'))).toBe('clean.py')
    expect(runLine(languageById('python'), 'clean.py')).toBe('python clean.py')
    expect(runLine(languageById('r'), 'a.R')).toBe('Rscript a.R')
    expect(runLine(languageById('node'), 'a.js')).toBe('node a.js')
    expect(runLine(languageById('shell'), 'a.sh')).toBe('sh a.sh')
  })
  it('knows a run line that points at one of the workflow’s files', () => {
    expect(fileOfRunLine('python clean.py', ['clean.py'])).toBe('clean.py')
    expect(fileOfRunLine('python clean.py', [])).toBeNull()
    expect(fileOfRunLine('python clean.py --fast', ['clean.py'])).toBeNull()
  })
  it('says when inline commands look like another language', () => {
    expect(looksLike('import csv\nprint(1)')?.id).toBe('python')
    expect(looksLike('library(dplyr)\nx <- 1')?.id).toBe('r')
    expect(looksLike("const fs = require('fs')")?.id).toBe('node')
    expect(looksLike('echo hi > "$CIVEX_OUT/x"')).toBeNull()
    expect(looksLike('python clean.py')).toBeNull()
    expect(inlineWarning('def f():\n  pass')).toBe(
      'This looks like Python, but it runs as shell commands. Move it to a .py file.',
    )
  })
})
