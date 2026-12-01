import { describe, expect, it } from 'vitest'
import { parse } from 'yaml'
import {
  newStepId,
  readDraft,
  renameRef,
  stemFor,
  writeDraft,
} from './workflowModel'

const HAND_WRITTEN = `# Made by hand
name: Calculate stats
description: >
  When a contour file is uploaded.
record_schema: Selection
triggers:
  record_updated:
    schema: Selection
    fields: [contour_file]
steps:
  - id: load
    plugin: civex.load_file
    timeout: 30 # seconds
    config:
      field: contour_file

  - id: parse
    plugin: civex.parse_table
    config:
      delimiter: ","
    inputs:
      bytes: load.bytes
`

function draftOf(content: string) {
  const r = readDraft(content)
  if (!r.ok) throw new Error(r.problem)
  return r.draft
}

describe('readDraft', () => {
  it('reads what the form shows', () => {
    const d = draftOf(HAND_WRITTEN)
    expect(d.name).toBe('Calculate stats')
    expect(d.enabled).toBe(true)
    expect(d.schema).toBe('Selection')
    expect(d.onUpdated).toBe(true)
    expect(d.onCreated).toBe(false)
    expect(d.watchFields).toEqual(['contour_file'])
    expect(d.steps.map((s) => s.id)).toEqual(['load', 'parse'])
    expect(d.steps[1].inputs).toEqual({ bytes: 'load.bytes' })
  })

  it('takes the schema from the trigger when record_schema is missing', () => {
    const d = draftOf(
      'name: x\ntriggers:\n  record_created:\n    schema: doc\nsteps: []\n',
    )
    expect(d.schema).toBe('doc')
    expect(d.onCreated).toBe(true)
  })

  it('says why it cannot show broken YAML', () => {
    const r = readDraft('name: [unclosed')
    expect(r.ok).toBe(false)
  })
})

describe('writeDraft', () => {
  it('changes nothing when nothing changed', () => {
    expect(writeDraft(HAND_WRITTEN, draftOf(HAND_WRITTEN))).toBe(HAND_WRITTEN)
  })

  it('keeps comments and keys the form does not own', () => {
    const d = draftOf(HAND_WRITTEN)
    d.steps[1].config = { delimiter: 'tab' }
    d.enabled = false
    const out = writeDraft(HAND_WRITTEN, d)
    expect(out).toContain('# Made by hand')
    expect(out).toContain('timeout: 30 # seconds')
    expect(out).toContain('delimiter: tab')
    expect(parse(out).enabled).toBe(false)
  })

  it('reorders, removes and adds steps', () => {
    const d = draftOf(HAND_WRITTEN)
    d.steps = [
      d.steps[1],
      {
        id: 'save',
        plugin: 'civex.save_fields',
        config: {},
        inputs: { updates: 'parse.table' },
        condition: '',
      },
    ]
    const wf = parse(writeDraft(HAND_WRITTEN, d))
    expect(wf.steps.map((s: { id: string }) => s.id)).toEqual(['parse', 'save'])
    expect(wf.steps[1]).toEqual({
      id: 'save',
      plugin: 'civex.save_fields',
      inputs: { updates: 'parse.table' },
    })
  })

  it('writes triggers from the schema and drops them when none is on', () => {
    const d = draftOf(HAND_WRITTEN)
    d.onCreated = true
    d.watchFields = []
    let wf = parse(writeDraft(HAND_WRITTEN, d))
    expect(wf.triggers).toEqual({
      record_updated: { schema: 'Selection' },
      record_created: { schema: 'Selection' },
    })
    d.onCreated = false
    d.onUpdated = false
    wf = parse(writeDraft(HAND_WRITTEN, d))
    expect(wf.triggers).toBeUndefined()
    expect(wf.record_schema).toBe('Selection')
  })

  it('writes inputs, conditions and drops blank settings', () => {
    const d = draftOf('name: x\nsteps: []\n')
    d.inputs = [{ key: 'files', type: 'files', label: 'Contour files' }]
    d.steps = [
      {
        id: 'match',
        plugin: 'civex.match_files_to_records',
        config: { schema: 'Selection', dataset: '' },
        inputs: { files: '__input__.files' },
        condition: 'other.ok == True',
      },
    ]
    const wf = parse(writeDraft('name: x\nsteps: []\n', d))
    expect(wf.inputs).toEqual({
      files: { type: 'files', label: 'Contour files' },
    })
    expect(wf.steps[0].config).toEqual({ schema: 'Selection' })
    expect(wf.steps[0].if).toBe('other.ok == True')
  })
})

describe('names', () => {
  it('makes step ids that do not clash', () => {
    expect(newStepId('Read a file', [])).toBe('read_a_file')
    expect(newStepId('Read a file', ['read_a_file'])).toBe('read_a_file_2')
  })
  it('makes a file stem from a name', () => {
    expect(stemFor('Fill the date from the name!')).toBe(
      'fill-the-date-from-the-name',
    )
  })
})

describe('a step that uses a folder', () => {
  it('reads and writes uses and with, and no plugin', () => {
    const text =
      'name: x\nsteps:\n  - id: s\n    uses: ./c\n    with: {n: 1}\n    timeout: 9\n'
    const read = readDraft(text)
    if (!read.ok) throw new Error(read.problem)
    expect(read.draft.steps[0]).toMatchObject({ uses: './c', with: { n: 1 } })
    const d = {
      ...read.draft,
      steps: [{ ...read.draft.steps[0], with: { n: 2, mode: 'full' } }],
    }
    const out = parse(writeDraft(text, d))
    expect(out.steps[0]).toEqual({
      id: 's',
      uses: './c',
      with: { n: 2, mode: 'full' },
      timeout: 9,
    })
  })

  it('drops uses and with when the step becomes an action', () => {
    const text = 'name: x\nsteps:\n  - id: s\n    uses: ./c\n    with: {n: 1}\n'
    const read = readDraft(text)
    if (!read.ok) throw new Error(read.problem)
    const step = {
      ...read.draft.steps[0],
      plugin: 'civex.load_file',
      uses: undefined,
      with: undefined,
    }
    const out = parse(writeDraft(text, { ...read.draft, steps: [step] }))
    expect(out.steps[0]).toEqual({ id: 's', plugin: 'civex.load_file' })
  })
})

describe('a step whose code is a file', () => {
  const yaml = 'name: w\nsteps:\n  - id: clean\n    file: clean.py\n'

  it('reads `file:` as a commands step with the line civex runs', () => {
    const run = draftOf(yaml).steps[0].run
    expect(run).toMatchObject({ file: 'clean.py', command: 'python clean.py' })
  })

  it('writes `file:` and no run line, and back again', () => {
    const draft = draftOf(yaml)
    const out = writeDraft(yaml, draft)
    expect(parse(out).steps[0]).toEqual({ id: 'clean', file: 'clean.py' })
    const run = { ...draft.steps[0].run!, file: undefined, command: 'echo hi' }
    const back = writeDraft(yaml, {
      ...draft,
      steps: [{ ...draft.steps[0], run }],
    })
    expect(parse(back).steps[0]).toEqual({ id: 'clean', run: 'echo hi' })
  })

  it('turns a run line into `file:`', () => {
    const hand = 'name: w\nsteps:\n  - id: clean\n    run: python clean.py\n'
    const draft = draftOf(hand)
    const run = { ...draft.steps[0].run!, file: 'clean.py' }
    const out = writeDraft(hand, {
      ...draft,
      steps: [{ ...draft.steps[0], run }],
    })
    expect(parse(out).steps[0]).toEqual({ id: 'clean', file: 'clean.py' })
  })
})

describe('values asked for at start', () => {
  it('reads and writes a default, keeping its type', () => {
    const yaml =
      'name: w\ninputs:\n  cutoff: {type: value, label: Cutoff, default: 40, description: kept}\nsteps: []\n'
    const d = { draft: draftOf(yaml) }
    expect(d.draft.inputs).toEqual([
      { key: 'cutoff', type: 'value', label: 'Cutoff', default: 40 },
    ])
    expect(writeDraft(yaml, d.draft)).toBe(yaml)
    const changed = writeDraft(yaml, {
      ...d.draft,
      inputs: [{ ...d.draft.inputs[0], default: 'high' }],
    })
    expect(parse(changed).inputs.cutoff).toEqual({
      type: 'value',
      label: 'Cutoff',
      default: 'high',
      description: 'kept',
    })
    const none = writeDraft(yaml, {
      ...d.draft,
      inputs: [{ ...d.draft.inputs[0], default: null }],
    })
    expect(parse(none).inputs.cutoff.default).toBeUndefined()
  })
})

describe('renameRef', () => {
  it('renames a value in the saved if: and settings, not other values', () => {
    const yaml = `name: w
inputs:
  cut: {type: value, default: 1}
steps:
  - id: save
    uses: civex.set_fields@1
    if: __input__.cut > 3 and __input__.cut_2 < 1
    inputs: {x: __input__.cut}
    with:
      fields: {note: "over __input__.cut"}
`
    const read = readDraft(yaml)
    if (!read.ok) throw new Error(read.problem)
    const draft = read.draft
    const steps = renameRef(draft.steps, '__input__.cut', '__input__.limit')
    const out = writeDraft(yaml, { ...draft, steps })
    expect(out).toContain('if: __input__.limit > 3 and __input__.cut_2 < 1')
    expect(out).toContain('x: __input__.limit')
    expect(out).toContain('over __input__.limit')
    expect(out).not.toMatch(/__input__\.cut\b(?!_)/)
  })
})

describe('what starts it after another workflow, and its condition', () => {
  const FOLLOWS = `name: After
record_schema: Selection
triggers:
  workflow_finished:
    workflow: Import
  where:
    field: note
    op: is_null
    value: false
  some_later_trigger: {x: 1}
steps: []
`

  it('reads and writes them back unchanged, keeping keys it does not know', () => {
    const read = readDraft(FOLLOWS)
    if (!read.ok) throw new Error(read.problem)
    expect(read.draft.after).toEqual({ workflow: 'Import', when: 'succeeded' })
    expect(read.draft.onlyWhere).toEqual({
      field: 'note',
      op: 'is_null',
      value: false,
    })
    expect(writeDraft(FOLLOWS, read.draft)).toBe(FOLLOWS)
  })

  it('writes either way, and drops both when they are turned off', () => {
    const read = readDraft(FOLLOWS)
    if (!read.ok) throw new Error(read.problem)
    const either = parse(
      writeDraft(FOLLOWS, {
        ...read.draft,
        after: { workflow: 'Import', when: 'finished' },
      }),
    )
    expect(either.triggers.workflow_finished).toEqual({
      workflow: 'Import',
      when: 'finished',
    })
    const off = parse(
      writeDraft(FOLLOWS, { ...read.draft, after: null, onlyWhere: null }),
    )
    expect(off.triggers).toEqual({ some_later_trigger: { x: 1 } })
    const none = parse(
      writeDraft('name: A\nsteps: []\n', {
        ...read.draft,
        after: null,
        onlyWhere: { and: [] }, // ticked, nothing chosen yet
      }),
    )
    expect(none.triggers).toBeUndefined()
  })
})
