import { describe, expect, it } from 'vitest'
import { parse } from 'yaml'
import { readDraft, writeDraft, type WorkflowDraft } from './workflowModel'

const RUN_FLOW = `# Hand written
name: Contour stats
runs_on: server
image: python:3.12-slim
needs:
  network: [pypi]
  secrets: []
children:
  - Recording
triggers:
  record_updated:
    schema: Selection
    fields: [contour_file]
  schedule:
    cron: "0 3 * * *"
    schema: Selection
    where: {field: status, op: eq, value: new}
    limit: 50
record_schema: Selection
future_key: keep me
steps:
  - id: stats # the script
    timeout: 60
    files: [contour_file]
    setup:
      - pip install numpy
    run: |
      python stats.py
      echo done
  - id: apply
    plugin: civex.apply@1
`

function draft(content: string): WorkflowDraft {
  const r = readDraft(content)
  if (!r.ok) throw new Error(r.problem)
  return r.draft
}

describe('the editor model', () => {
  it('reads when, on what and do from a workflow with run: steps', () => {
    const d = draft(RUN_FLOW)
    expect(d.runsOn).toBe('server')
    expect(d.image).toBe('python:3.12-slim')
    expect(d.network).toEqual(['pypi'])
    expect(d.children).toEqual([{ schema: 'Recording', files: [] }])
    expect(d.onUpdated).toBe(true)
    expect(d.schedule).toMatchObject({
      cron: '0 3 * * *',
      records: true,
      limit: 50,
    })
    expect(d.steps[0].run).toEqual({
      command: 'python stats.py\necho done\n',
      image: '',
      setup: ['pip install numpy'],
      files: ['contour_file'],
      outputs: [],
    })
  })

  it('round-trips exactly, and a run step never gets a plugin key', () => {
    const d = draft(RUN_FLOW)
    expect(writeDraft(RUN_FLOW, d)).toBe(RUN_FLOW)
    const edited = writeDraft(RUN_FLOW, {
      ...d,
      steps: [
        { ...d.steps[0], run: { ...d.steps[0].run!, image: 'node:22-slim' } },
      ],
    })
    const out = parse(edited)
    expect(out.steps[0].plugin).toBeUndefined()
    expect(out.steps[0].image).toBe('node:22-slim')
    expect(out.steps[0].timeout).toBe(60)
    expect(out.future_key).toBe('keep me')
    expect(edited).toContain('# Hand written')
    expect(edited).toContain('# the script')
  })

  it('edits the schedule, network and children, leaving other keys', () => {
    const d = draft(RUN_FLOW)
    const out = parse(
      writeDraft(RUN_FLOW, {
        ...d,
        schedule: { ...d.schedule!, cron: '0 * * * *', limit: null },
        network: null,
        children: [{ schema: 'Recording', files: ['audio'] }],
      }),
    )
    expect(out.triggers.schedule.cron).toBe('0 * * * *')
    expect(out.triggers.schedule.limit).toBeUndefined()
    expect(out.triggers.schedule.where).toEqual({
      field: 'status',
      op: 'eq',
      value: 'new',
    })
    expect(out.needs).toEqual({ secrets: [] })
    expect(out.children).toEqual({ Recording: { files: ['audio'] } })
    expect(out.triggers.record_updated.fields).toEqual(['contour_file'])
  })

  it('writes a new workflow with its new keys before the steps', () => {
    const base = 'name: A\nsteps: []\n'
    const d = draft(base)
    const text = writeDraft(base, {
      ...d,
      schema: 'Selection',
      runsOn: 'server',
      image: 'node:22-slim',
      schedule: { cron: '0 0 * * *', records: false, where: null, limit: null },
      steps: [
        {
          id: 'go',
          plugin: '',
          config: {},
          inputs: {},
          condition: '',
          run: {
            command: 'node a.js',
            image: '',
            setup: [],
            files: [],
            outputs: [],
          },
        },
      ],
    })
    expect(text.indexOf('runs_on')).toBeLessThan(text.indexOf('steps:'))
    expect(text.indexOf('image:')).toBeLessThan(text.indexOf('steps:'))
    const out = parse(text)
    expect(out.triggers.schedule).toEqual({ cron: '0 0 * * *' })
    expect(out.steps).toEqual([{ id: 'go', run: 'node a.js' }])
  })

  it('reads run: as a mapping and writes back into it', () => {
    const src =
      'name: A\nsteps:\n  - id: s\n    run:\n      command: ls\n      image: node:22-slim\n'
    const d = draft(src)
    expect(d.steps[0].run?.command).toBe('ls')
    const out = parse(
      writeDraft(src, {
        ...d,
        steps: [
          { ...d.steps[0], run: { ...d.steps[0].run!, setup: ['npm i'] } },
        ],
      }),
    )
    expect(out.steps[0].run).toEqual({
      command: 'ls',
      image: 'node:22-slim',
      setup: 'npm i',
    })
  })

  it('writes a changed setup as one block and keeps an untouched list', () => {
    const src =
      'name: A\nsteps:\n  - id: s\n    run: ls\n    image: i\n    setup:\n      - apt-get update\n      - pip install a\n'
    const d = draft(src)
    expect(d.steps[0].run?.setup).toEqual(['apt-get update', 'pip install a'])
    expect(writeDraft(src, d)).toContain('      - pip install a')
    const block = 'cd /opt\nfor p in a b; do echo $p; done\n'
    const out = writeDraft(src, {
      ...d,
      steps: [{ ...d.steps[0], run: { ...d.steps[0].run!, setup: [block] } }],
    })
    expect(out).toContain('setup: |')
    expect(parse(out).steps[0].setup).toBe(block)
    expect(draft(out).steps[0].run?.setup).toEqual([block])
  })
})

describe('for_each and outputs', () => {
  it('reads and writes them without disturbing the rest', () => {
    const yaml = `name: w
steps:
  - id: a
    run: |
      civex output rows=3 # keep
    outputs: [rows]
  - id: b
    for_each: a.rows
    run: echo $CIVEX_ITEM
  - id: apply
    plugin: civex.apply@1
`
    const draft_ = draft(yaml)
    expect(draft_.steps[0].run!.outputs).toEqual(['rows'])
    expect(draft_.steps[1].forEach).toBe('a.rows')
    expect(writeDraft(yaml, draft_)).toBe(yaml)
    draft_.steps[1].forEach = undefined
    expect(writeDraft(yaml, draft_)).not.toContain('for_each')
  })
})
