import { describe, expect, it } from 'vitest'
import { checkDraft, placeIssues } from './workflowChecks'
import { emptyDraft } from './workflowModel'
import { cronProblem, readRepeat, writeRepeat } from './cron'

const runStep = (over: object = {}) => ({
  id: 'go',
  plugin: '',
  config: {},
  inputs: {},
  condition: '',
  run: { command: 'ls', image: '', setup: [], files: [], outputs: [], ...over },
})

describe('checkDraft', () => {
  it('finds what civex would refuse, by field', () => {
    const d = {
      ...emptyDraft(),
      name: 'A',
      schema: 'rec',
      schedule: { cron: '* *', records: true, where: null, limit: null },
      steps: [runStep({ command: ' ', setup: ['pip i x'], image: 'a b' })],
    }
    const p = checkDraft(d, [])
    expect(p.cron).toMatch(/five parts/)
    expect(p.host).toMatch(/host/)
    expect(p['go/command']).toBeTruthy()
    expect(p['go/image']).toBeTruthy()
    expect(p['go/setup']).toBeUndefined()
  })

  it('wants an environment for setup, and a known file field', () => {
    const d = {
      ...emptyDraft(),
      name: 'A',
      schema: 'rec',
      steps: [runStep({ setup: ['x'], files: ['nope'] })],
    }
    const p = checkDraft(d, ['audio'])
    expect(p['go/setup']).toMatch(/environment/)
    expect(p['go/files']).toMatch(/nope/)
  })
})

describe('placeIssues', () => {
  it('puts a message beside the field it names, the rest with the step', () => {
    const { fields, rest } = placeIssues([
      { step: 'go', message: "Step 'go' `setup` goes with `image`" },
      { step: 'go', message: 'something else' },
      { step: null, message: 'cron minute: 70 is outside 0-59' },
    ])
    expect(fields['go/setup']).toMatch(/goes with/)
    expect(fields.cron).toMatch(/outside/)
    expect(rest.get('go')).toEqual(['something else'])
  })
})

describe('cron', () => {
  it('reads the plain choices and keeps the rest as text', () => {
    expect(readRepeat('30 * * * *')).toEqual({ kind: 'hourly', minute: 30 })
    expect(readRepeat('0 3 * * 1')).toEqual({
      kind: 'weekly',
      day: 1,
      hour: 3,
      minute: 0,
    })
    expect(readRepeat('*/5 * * * *').kind).toBe('custom')
    expect(writeRepeat(readRepeat('15 4 * * *'))).toBe('15 4 * * *')
    expect(cronProblem('*/5 1-3 * * 1,2')).toBeNull()
    expect(cronProblem('0 24 * * *')).toMatch(/outside/)
  })
})
