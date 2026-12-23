import { describe, expect, it } from 'vitest'
import type { StepInfo } from '../api/steps'
import { STEP_INFOS } from '../test/stepInfos'
import type { DraftStep } from './workflowModel'
import {
  brokenGets,
  givesOf,
  missingGets,
  portsAbove,
  SAVE,
  wired,
} from './stepPorts'

const infos: StepInfo[] = STEP_INFOS
const step = (id: string, more: Partial<DraftStep>): DraftStep => ({
  id,
  uses: '',
  config: {},
  gets: {},
  gives: {},
  condition: '',
  ...more,
})
const read = step('read', { uses: 'civex/records' })
const work = step('work', {
  run: 'python a.py',
  gets: { rows: 'records' },
  gives: { made: { kind: 'table' }, n: { kind: 'value' } },
})
const save = step('save', { uses: SAVE })

describe('what a step gives', () => {
  it('is its own ports, or those it names', () => {
    expect(givesOf(read, infos).map((p) => [p.name, p.kind])).toEqual([
      ['records', 'table'],
      ['files', 'files'],
    ])
    const named = { ...read, gives: { plates: { slot: 'records' } } }
    expect(givesOf(named, infos).map((p) => [p.name, p.kind])).toEqual([
      ['plates', 'table'],
    ])
    expect(givesOf(work, infos).map((p) => p.kind)).toEqual(['table', 'value'])
  })
})

describe('what a step can take', () => {
  it('is what is given at the start and above it, never below', () => {
    const inputs = [{ key: 'cut', type: 'value' as const, label: 'Cutoff' }]
    const ports = portsAbove(1, [read, work, save], inputs, infos)
    expect(ports.map((p) => [p.name, p.from])).toEqual([
      ['cut', null],
      ['records', 0],
      ['files', 0],
    ])
  })

  it('is broken once its step is below or gone', () => {
    expect(brokenGets(1, [read, work], [], infos)).toEqual([])
    expect(brokenGets(0, [work, read], [], infos)).toEqual([
      ['rows', 'records'],
    ])
  })
})

describe('a new step', () => {
  it('gives ports under names nothing else has', () => {
    const again = wired(
      step('more', { uses: 'civex/records' }),
      1,
      [read],
      [],
      infos,
    )
    expect(again.gives).toEqual({
      records_2: { slot: 'records' },
      files_2: { slot: 'files' },
    })
  })

  it('takes the nearest port of the kind it needs', () => {
    const at = wired(save, 2, [read, work], [], infos)
    expect(at.gets).toEqual({ rows: 'made' })
    const files = [{ key: 'chosen', type: 'files' as const, label: '' }]
    expect(wired(save, 0, [], files, infos).gets).toEqual({ files: 'chosen' })
    const table = step('t', { uses: 'civex/table' })
    expect(wired(table, 0, [], files, infos).gets).toEqual({ files: 'chosen' })
    expect(missingGets(table, infos).map((s) => s.name)).toEqual(['files'])
  })
})
