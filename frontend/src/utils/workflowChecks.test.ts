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
  run: { command: 'ls', files: [], ...over },
})

describe('checkDraft', () => {
  it('finds what civex would refuse, by field', () => {
    const d = {
      ...emptyDraft(),
      name: 'A',
      schema: 'rec',
      schedule: { cron: '* *', records: true, where: null, limit: null },
      setup: {
        hub: { image: 'a b', commands: [] },
        computer: { commands: [] },
      },
      steps: [runStep({ command: ' ' })],
    }
    const p = checkDraft(d, [])
    expect(p.cron).toMatch(/five parts/)
    expect(p['go/command']).toBeTruthy()
    expect(p.image).toBeTruthy()
  })

  it('wants one command line, a starting point for the hub, and a known file field', () => {
    const d = {
      ...emptyDraft(),
      name: 'A',
      schema: 'rec',
      setup: { hub: { image: ' ', commands: [] }, computer: { commands: [] } },
      steps: [runStep({ command: 'a\nb', files: ['nope'] })],
    }
    const p = checkDraft(d, ['audio'])
    expect(p.image).toMatch(/starts from/)
    expect(p['go/command']).toMatch(/One line/)
    expect(p['go/files']).toMatch(/nope/)
  })
})

describe('placeIssues', () => {
  it('puts a message beside the field it names, the rest with the step', () => {
    const { fields, rest } = placeIssues([
      { step: 'go', message: '`run` is one command line' },
      { step: 'go', message: 'something else' },
      { step: null, message: 'cron minute: 70 is outside 0-59' },
    ])
    expect(fields['go/command']).toMatch(/one command line/)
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
