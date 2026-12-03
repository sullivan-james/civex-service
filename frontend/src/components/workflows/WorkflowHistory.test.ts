import { describe, expect, it } from 'vitest'
import { filePairs } from './WorkflowHistory'

const file = (path: string, text: string) => ({
  path,
  version: 1,
  text,
  sha256: text,
  size: text.length,
})

describe('filePairs', () => {
  it('lists the YAML and only the files that differ', () => {
    const a = {
      version: 1,
      content: 'name: A\n',
      files: [file('same.py', 'x'), file('old.py', 'a')],
    }
    const b = {
      version: 2,
      content: 'name: B\n',
      files: [file('same.py', 'x'), file('old.py', 'b'), file('new.R', 'n')],
    }
    expect(filePairs(a, b)).toEqual([
      { path: 'workflow.yaml', a: 'name: A\n', b: 'name: B\n' },
      { path: 'new.R', a: null, b: 'n' },
      { path: 'old.py', a: 'a', b: 'b' },
    ])
  })

  it('shows everything of the first version', () => {
    const b = { version: 1, content: 'name: A\n', files: [file('s.sh', 'x')] }
    expect(filePairs(null, b).map((p) => p.path)).toEqual([
      'workflow.yaml',
      's.sh',
    ])
  })
})
