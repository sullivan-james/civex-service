import { describe, expect, it } from 'vitest'
import {
  APPLY_STEP,
  applyHint,
  readDraft,
  savesChangesFrom,
  withImplicitApply,
  writeDraft,
  type DraftStep,
} from './workflowModel'

const code = (id: string, ownChildren = false): DraftStep => ({
  id,
  plugin: '',
  config: {},
  inputs: {},
  condition: '',
  run: {
    command: 'true',
    image: '',
    setup: [],
    files: [],
    outputs: [],
    ...(ownChildren ? { ownChildren: true } : {}),
  },
})
const builtin = (id: string): DraftStep => ({
  id,
  plugin: 'civex.save@1',
  config: {},
  inputs: {},
  condition: '',
})
const shape = (steps: DraftStep[]) =>
  steps.map((s) => (s.plugin === APPLY_STEP ? 'APPLY' : s.id))

describe('implicit Apply', () => {
  it('goes before a built-in after code and at the end', () => {
    expect(
      shape(withImplicitApply([code('a'), builtin('b'), code('c')])),
    ).toEqual(['a', 'APPLY', 'b', 'c', 'APPLY'])
  })
  it('goes before code handed child records after code', () => {
    expect(shape(withImplicitApply([code('a'), code('b', true)]))).toEqual([
      'a',
      'APPLY',
      'b',
      'APPLY',
    ])
    expect(shape(withImplicitApply([code('a'), code('b')], true))).toEqual([
      'a',
      'APPLY',
      'b',
      'APPLY',
    ])
    expect(shape(withImplicitApply([code('a'), code('b')]))).toEqual([
      'a',
      'b',
      'APPLY',
    ])
  })
  it('leaves a workflow with an Apply, or with no code, as it is', () => {
    const steps = [
      code('a'),
      { ...builtin('x'), plugin: APPLY_STEP },
      code('b'),
    ]
    expect(withImplicitApply(steps)).toBe(steps)
    const plain = [builtin('a')]
    expect(withImplicitApply(plain)).toBe(plain)
  })
  it('names a second Apply apart from the first and from taken ids', () => {
    const out = withImplicitApply([code('apply'), builtin('b'), code('c')])
    expect(out.filter((s) => s.plugin === APPLY_STEP).map((s) => s.id)).toEqual(
      ['apply_2', 'apply_3'],
    )
  })
  it('is added at load and written on the next save', () => {
    const yaml = 'name: W\nsteps:\n  - id: a\n    run: echo hi\n'
    const read = readDraft(yaml)
    if (!read.ok) throw new Error(read.problem)
    expect(shape(read.draft.steps)).toEqual(['a', 'APPLY'])
    expect(writeDraft(yaml, read.draft)).toContain('plugin: civex.apply@1')
  })
})

describe('applyHint', () => {
  it('shows on a step that needs changes above with no Apply between', () => {
    const steps = [code('a'), builtin('b')]
    expect(applyHint(steps, 1)).toBe(
      "Doesn't see the changes above until Save to record.",
    )
    expect(applyHint(steps, 0)).toBeNull()
    const applied = withImplicitApply(steps)
    expect(applyHint(applied, 2)).toBeNull()
    expect(applyHint([code('a'), code('b')], 1)).toBeNull()
  })
})

describe('savesChangesFrom', () => {
  const step = (id: string, extra: Partial<DraftStep> = {}): DraftStep => ({
    id,
    plugin: '',
    config: {},
    inputs: {},
    condition: '',
    ...extra,
  })
  const codeStep = { run: { command: 'x', image: '' } } as Partial<DraftStep>
  it('names the code steps since the Apply before', () => {
    const steps = [
      step('a', codeStep),
      step('apply', { plugin: APPLY_STEP }),
      step('b', codeStep),
      step('tidy', { plugin: 'civex.other@1' }),
      step('c', codeStep),
      step('apply_2', { plugin: APPLY_STEP }),
    ]
    expect(savesChangesFrom(steps, 5)).toBe(
      'Saves what steps 3 (b) and 5 (c) made',
    )
    expect(savesChangesFrom(steps, 1)).toBe('Saves what step 1 (a) made')
    expect(savesChangesFrom([step('x', { plugin: APPLY_STEP })], 0)).toBe(
      'No code step above to save from.',
    )
  })
  it('names a step by the name it was given, with what the last test made', () => {
    const steps = [
      step('ctr', { ...codeStep, name: 'Count calls' }),
      step('apply', { plugin: APPLY_STEP }),
    ]
    expect(savesChangesFrom(steps, 1)).toBe(
      'Saves what step 1 (Count calls) made',
    )
    const made = (id: string) =>
      id === 'ctr'
        ? {
            fields: Array.from({ length: 54 }, (_, i) => `f${i}`),
            files: 1,
            created: 0,
          }
        : null
    expect(savesChangesFrom(steps, 1, made)).toBe(
      'Saves what step 1 (Count calls) made: 54 fields, 1 file',
    )
  })
})
