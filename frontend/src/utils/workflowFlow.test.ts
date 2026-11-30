import { describe, expect, it } from 'vitest'
import { emptyDraft, type DraftStep } from './workflowModel'
import { flowOf, startSentence } from './workflowFlow'

const run = (id: string, command: string): DraftStep => ({
  id,
  plugin: '',
  config: {},
  inputs: {},
  condition: '',
  run: { command, image: '', setup: [], files: [], outputs: [] },
})

describe('workflowFlow', () => {
  it('takes a field of the record as a get from the start', () => {
    const a = {
      ...run('one', 'x'),
      inputs: { audio: '__record__.audio' },
    }
    expect(flowOf({ ...emptyDraft(), steps: [a] }, [], [])[0].gets).toEqual([
      { name: 'audio', from: null, output: 'audio' },
    ])
  })

  it('traces a step that gets an earlier step’s output, and a loop', () => {
    const a = run('one', 'echo 3 > "$CIVEX_OUT/rows"')
    a.run!.outputs = ['rows']
    const b = {
      ...run('two', 'x'),
      inputs: { rows: 'one.rows' },
      forEach: 'one.rows',
    }
    const flows = flowOf({ ...emptyDraft(), steps: [a, b] }, [], [])
    expect(flows[0].gives).toEqual(['rows'])
    expect(flows[1].gets).toEqual([
      { name: 'rows', from: 'one', output: 'rows' },
      { name: 'item', from: 'one', output: 'rows' },
    ])
  })

  it('says the start as one sentence', () => {
    const d = {
      ...emptyDraft(),
      onUpdated: true,
      schedule: { cron: '', records: true, where: null, limit: null },
    }
    expect(startSentence(d, 'Recording')).toEqual([
      'When a Recording changes',
      'on a schedule',
      'by hand',
      'for each Recording',
    ])
  })
})
