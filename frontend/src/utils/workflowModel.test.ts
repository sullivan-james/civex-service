import { describe, expect, it } from 'vitest'
import { parse } from 'yaml'
import {
  cleanSite,
  newStepId,
  placesOf,
  readDraft,
  renamePort,
  stemFor,
  writeDraft,
} from './workflowModel'

const HAND_WRITTEN = `# Made by hand
format: 2
name: Calculate stats
description: >
  When a contour file is uploaded.
environment:
  image: python:3.12-slim
  layers:
    - pip install numpy
triggers:
  record_updated:
    schema: Selection
    fields: [contour_file]
needs:
  resources: {cpu: 2, timeout: 120}
permissions:
  network: {steps: [api.example.com]}
  secrets: [API_KEY]
future_key: keep me
steps:
  - id: read
    uses: civex/records
    config:
      fields: [contour_file]
    gives:
      rows: {slot: records}
      contours: {slot: files}

  - id: stats # the script
    run: python stats.py
    timeout: 30 # seconds
    gets: [rows, contours]
    gives: {means: table, count: {kind: value, keep: true}}
  - id: keep
    uses: civex/save
    if: count > 0
    gets: {rows: means}
    config: {schema: Selection}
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
    expect(d.environment).toEqual({
      image: 'python:3.12-slim',
      layers: ['pip install numpy'],
    })
    expect(d.resources).toEqual({ cpu: 2, timeout: 120 })
    expect(d.permissions).toEqual({
      review: false,
      network: { setup: [], steps: ['api.example.com'] },
      secrets: ['API_KEY'],
      computer: 'own_folder',
    })
  })

  it('reads ports in their short and long forms', () => {
    const [read, stats, keep] = draftOf(HAND_WRITTEN).steps
    expect(read.gives).toEqual({
      rows: { slot: 'records' },
      contours: { slot: 'files' },
    })
    expect(stats.run).toBe('python stats.py')
    expect(stats.gets).toEqual({ rows: 'rows', contours: 'contours' })
    expect(stats.gives).toEqual({
      means: { kind: 'table' },
      count: { kind: 'value', keep: true },
    })
    expect(keep.gets).toEqual({ rows: 'means' })
    expect(keep.condition).toBe('count > 0')
  })

  it('says why it cannot show broken YAML or the old format', () => {
    expect(readDraft('name: [unclosed').ok).toBe(false)
    const old = readDraft('name: x\nsteps: []\n')
    expect(!old.ok && old.problem).toContain('format 2')
  })
})

describe('writeDraft', () => {
  it('changes nothing when nothing changed', () => {
    expect(writeDraft(HAND_WRITTEN, draftOf(HAND_WRITTEN))).toBe(HAND_WRITTEN)
  })

  it('starts a new workflow in format 2', () => {
    const out = writeDraft('', { ...draftOf(''), name: 'New' })
    expect(out.startsWith('format: 2\nname: New\n')).toBe(true)
  })

  it('keeps comments and keys the form does not own', () => {
    const d = draftOf(HAND_WRITTEN)
    d.steps[0].config = { fields: ['label'], where: '' }
    d.enabled = false
    const out = writeDraft(HAND_WRITTEN, d)
    expect(out).toContain('# Made by hand')
    expect(out).toContain('timeout: 30 # seconds')
    const wf = parse(out)
    expect(wf.steps[0].config).toEqual({ fields: ['label'] })
    expect(wf.enabled).toBe(false)
    expect(wf.future_key).toBe('keep me')
  })

  it('reorders, removes and adds steps, with ports in their short form', () => {
    const d = draftOf(HAND_WRITTEN)
    d.steps = [
      d.steps[1],
      {
        id: 'more',
        run: 'python more.py',
        uses: '',
        config: {},
        gets: { means: 'means', n: 'count' },
        gives: { plot: { kind: 'files' } },
        condition: '',
      },
    ]
    const wf = parse(writeDraft(HAND_WRITTEN, d))
    expect(wf.steps.map((s: { id: string }) => s.id)).toEqual(['stats', 'more'])
    expect(wf.steps[1]).toEqual({
      id: 'more',
      run: 'python more.py',
      gets: { means: 'means', n: 'count' },
      gives: { plot: 'files' },
    })
  })

  it('writes triggers from the kind of record and drops them when none is on', () => {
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
  })

  it('runs on computers only without an environment', () => {
    const d = draftOf(HAND_WRITTEN)
    expect(placesOf(d)).toEqual(['hub', 'computers'])
    const out = writeDraft(HAND_WRITTEN, { ...d, environment: null })
    expect(parse(out).environment).toBeUndefined()
    expect(placesOf(draftOf(out))).toEqual(['computers'])
  })
})

describe('names', () => {
  it('makes step ids that do not clash and start with a letter', () => {
    expect(newStepId('Read a file', [])).toBe('read_a_file')
    expect(newStepId('Read a file', ['read_a_file'])).toBe('read_a_file_2')
    expect(newStepId('3D model', [])).toBe('d_model')
  })
  it('makes a file stem from a name', () => {
    expect(stemFor('Fill the date from the name!')).toBe(
      'fill-the-date-from-the-name',
    )
  })
  it('renames a port everywhere but in quotes and in what a script reads', () => {
    const steps = draftOf(HAND_WRITTEN).steps
    steps[2].condition = "count > 0 and count_2 != 'count'"
    const [, stats, keep] = renamePort(steps, 'count', 'n')
    expect(Object.keys(stats.gives)).toEqual(['means', 'n'])
    expect(keep.condition).toBe("n > 0 and count_2 != 'count'")
    const [, reads] = renamePort(steps, 'rows', 'all')
    expect(reads.gets).toEqual({ rows: 'all', contours: 'contours' })
  })
})

describe('values asked for at start', () => {
  it('reads and writes a default, keeping its type', () => {
    const yaml =
      'format: 2\nname: w\ninputs:\n  cutoff: {type: value, label: Cutoff, default: 40, description: kept}\nsteps: []\n'
    const d = draftOf(yaml)
    expect(d.inputs).toEqual([
      { key: 'cutoff', type: 'value', label: 'Cutoff', default: 40 },
    ])
    expect(writeDraft(yaml, d)).toBe(yaml)
    const cutoff = (value: unknown) =>
      parse(
        writeDraft(yaml, {
          ...d,
          inputs: [{ ...d.inputs[0], default: value }],
        }),
      ).inputs.cutoff
    expect(cutoff('high')).toEqual({
      type: 'value',
      label: 'Cutoff',
      default: 'high',
      description: 'kept',
    })
    expect(cutoff(null).default).toBeUndefined()
  })
})

describe('what starts it after another workflow, and its condition', () => {
  const FOLLOWS = `format: 2
name: After
triggers:
  record_created:
    schema: Selection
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
    expect(off.triggers).toEqual({
      record_created: { schema: 'Selection' },
      some_later_trigger: { x: 1 },
    })
    const none = parse(
      writeDraft('format: 2\nname: A\nsteps: []\n', {
        ...read.draft,
        onCreated: false,
        after: null,
        onlyWhere: { and: [] }, // ticked, nothing chosen yet
      }),
    )
    expect(none.triggers).toBeUndefined()
  })
})

describe('network', () => {
  const withNet = (net: string) =>
    `format: 2\nname: n\nsteps:\n  - id: s\n    run: "true"\npermissions:\n  network: ${net}\n`

  it.each([
    ['none', { setup: [], steps: 'none' }],
    ['setup', { setup: [], steps: 'none' }],
    ['full', { setup: [], steps: 'any' }],
    [
      '{setup: [a.org], steps: [b.org]}',
      { setup: ['a.org'], steps: ['b.org'] },
    ],
    ['{steps: any}', { setup: [], steps: 'any' }],
  ])('reads %s', (net, want) => {
    expect(draftOf(withNet(net)).permissions.network).toEqual(want)
  })

  it('writes only what differs from no internet', () => {
    const base = withNet('full')
    const d = draftOf(base)
    d.permissions.network = {
      setup: ['files.example.com'],
      steps: ['api.example.com'],
    }
    expect(parse(writeDraft(base, d)).permissions.network).toEqual({
      setup: ['files.example.com'],
      steps: ['api.example.com'],
    })
    d.permissions.network = { setup: [], steps: [] }
    expect(parse(writeDraft(base, d)).permissions).toBeUndefined()
  })

  it('cleans a pasted site and refuses what is not one', () => {
    expect(cleanSite(' HTTPS://Example.com/ ')).toBe('example.com')
    expect(cleanSite('*.example.com:8443')).toBe('*.example.com:8443')
    expect(cleanSite('example.com/path')).toBeNull()
    expect(cleanSite('10.0.0.1')).toBeNull()
    expect(cleanSite('*')).toBeNull()
  })
})
