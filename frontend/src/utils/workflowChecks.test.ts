import { describe, expect, it } from 'vitest'
import { checkDraft, placeIssues } from './workflowChecks'
import { emptyDraft } from './workflowModel'
import { cronProblem, readRepeat, writeRepeat } from './cron'

const runStep = (run: string) => ({
  id: 'go',
  uses: '',
  config: {},
  gets: {},
  gives: {},
  condition: '',
  run,
})

describe('checkDraft', () => {
  it('finds what civex would refuse, by field', () => {
    const d = {
      ...emptyDraft(),
      name: 'A',
      schema: 'rec',
      schedule: { cron: '* *', records: true, where: null, limit: null },
      environment: { image: 'a b', layers: [] },
      steps: [runStep(' ')],
    }
    const p = checkDraft(d)
    expect(p.cron).toMatch(/five parts/)
    expect(p['go/command']).toBeTruthy()
    expect(p.image).toBeTruthy()
  })

  it('wants one command line and an image to start from', () => {
    const d = {
      ...emptyDraft(),
      name: 'A',
      schema: 'rec',
      environment: { image: ' ', layers: [] },
      steps: [runStep('a\nb')],
    }
    const p = checkDraft(d)
    expect(p.image).toMatch(/starts from/)
    expect(p['go/command']).toMatch(/One line/)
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
