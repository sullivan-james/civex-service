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

import { defaultToServer, runsOn } from './stepScripts'

describe('where a workflow runs', () => {
  it('reads runs_on, a device when it says nothing', () => {
    expect(runsOn('name: a\nruns_on: server\nsteps: []')).toBe('server')
    expect(runsOn('name: a\nsteps: []')).toBe('device')
    expect(runsOn('name: a\nruns_on: device\n')).toBe('device')
  })
  it('adds the server only where no place is named', () => {
    expect(defaultToServer('name: a\nsteps: []')).toBe(
      'name: a\nruns_on: server\nsteps: []',
    )
    expect(defaultToServer('name: a\nruns_on: device\n')).toBe(
      'name: a\nruns_on: device\n',
    )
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
  it('reads a flow-style runs_on', () => {
    expect(runsOn('{name: a, runs_on: server}')).toBe('server')
  })
})
