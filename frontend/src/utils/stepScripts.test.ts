import { describe, it, expect } from 'vitest'
import { scriptPaths } from './stepScripts'

describe('scriptPaths', () => {
  it('lists each script a workflow runs once', () => {
    const yaml = [
      'steps:',
      '  - id: a',
      '    run:',
      '      script: steps/clean.py',
      '  - id: b',
      '    run:',
      '      script: "steps/fit.R"  # R',
      '  - id: c',
      '    run: {script: steps/clean.py}',
      '  - id: d',
      '    run:',
      '      image: img:1',
    ].join('\n')
    expect(scriptPaths(yaml)).toEqual(['steps/clean.py', 'steps/fit.R'])
  })
})

describe('flow style', () => {
  it('finds scripts inside braces', () => {
    expect(
      scriptPaths(
        'steps:\n  - id: a\n    run: {script: steps/x.py}\n  - {id: b, run: {script: "steps/y.py", x: 1}}\n  # script: steps/no.py',
      ),
    ).toEqual(['steps/x.py', 'steps/y.py'])
  })
})
