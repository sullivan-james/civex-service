import { describe, expect, it } from 'vitest'
import { emptyDraft, type DraftStep } from './workflowModel'
import { flowOf, savesPhrase, startSentence } from './workflowFlow'

const run = (id: string, more: Partial<DraftStep>): DraftStep => ({
  id,
  uses: '',
  run: 'x',
  config: {},
  gets: {},
  gives: {},
  condition: '',
  ...more,
})

describe('workflowFlow', () => {
  it('traces a port to the step that gives it, or to none', () => {
    const a = run('one', { gives: { calls: { kind: 'table' } } })
    const b = run('two', { gets: { rows: 'calls', x: 'gone' } })
    const flows = flowOf({ ...emptyDraft(), steps: [a, b] }, [])
    expect(flows[1].gets.map((g) => [g.name, g.port?.from])).toEqual([
      ['rows', 0],
      ['x', undefined],
    ])
  })

  it('says what its Save steps save', () => {
    const save = run('s', { run: undefined, uses: 'civex/save' })
    const d = { ...emptyDraft(), schema: 'call' }
    expect(savesPhrase(d)).toBe('saves no records')
    expect(savesPhrase({ ...d, steps: [save] })).toBe('saves calls')
  })

  it('says the start as one sentence', () => {
    const d = {
      ...emptyDraft(),
      onUpdated: true,
      schedule: { cron: '', records: true, where: null, limit: null },
    }
    expect(startSentence(d, 'Recording')).toBe(
      'Runs on Recordings · when you start it, when one changes, or on a schedule',
    )
  })
})
