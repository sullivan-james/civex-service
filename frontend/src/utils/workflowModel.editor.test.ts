import { describe, expect, it } from 'vitest'
import { parse } from 'yaml'
import {
  allowRule,
  emptyDraft,
  placesOf,
  readDraft,
  writeDraft,
  type WorkflowDraft,
} from './workflowModel'

const RUN_FLOW = `# Hand written
name: Contour stats
setup:
  hub:
    image: python:3.12-slim
    commands:
      - pip install numpy
  computer:
    commands: [pip install numpy]
needs:
  resources: {cpu: 2, timeout: 120}
permissions:
  data:
    - kind: Selection
      fields: [mean]
      can: [update]
  network: {steps: [api.example.com]}
  secrets: [API_KEY]
triggers:
  record_updated:
    schema: Selection
    fields: [contour_file]
record_schema: Selection
future_key: keep me
steps:
  - id: stats # the script
    files: [contour_file]
    run: python stats.py
`

function draft(content: string): WorkflowDraft {
  const r = readDraft(content)
  if (!r.ok) throw new Error(r.problem)
  return r.draft
}

describe('the editor model', () => {
  it('reads setup, resources and permissions', () => {
    const d = draft(RUN_FLOW)
    expect(d.setup).toEqual({
      hub: { image: 'python:3.12-slim', commands: ['pip install numpy'] },
      computer: { commands: ['pip install numpy'] },
    })
    expect(d.resources).toEqual({ cpu: 2, timeout: 120 })
    expect(d.permissions).toEqual({
      data: [{ kind: 'Selection', fields: ['mean'], can: ['update'] }],
      review: false,
      network: { setup: [], steps: ['api.example.com'] },
      secrets: ['API_KEY'],
      computer: 'own_folder',
    })
    expect(d.steps[0].run).toEqual({
      command: 'python stats.py',
      files: ['contour_file'],
    })
    expect(placesOf(d)).toEqual(['hub', 'computers'])
  })

  it('round-trips exactly, and a run step never gets a plugin key', () => {
    const d = draft(RUN_FLOW)
    expect(writeDraft(RUN_FLOW, d)).toBe(RUN_FLOW)
    const out = parse(
      writeDraft(RUN_FLOW, {
        ...d,
        steps: [{ ...d.steps[0], run: { command: 'Rscript a.R', files: [] } }],
      }),
    )
    expect(out.steps[0].plugin).toBeUndefined()
    expect(out.steps[0].run).toBe('Rscript a.R')
    expect(out.steps[0].files).toBeUndefined()
    expect(out.future_key).toBe('keep me')
  })

  it('runs on computers only without a hub setup', () => {
    const d = draft(RUN_FLOW)
    const out = writeDraft(RUN_FLOW, { ...d, setup: { ...d.setup, hub: null } })
    expect(parse(out).setup).toEqual({
      computer: { commands: ['pip install numpy'] },
    })
    expect(placesOf(draft(out))).toEqual(['computers'])
  })

  it('allows what a test changed: merged into the rule there is', () => {
    const d = draft(RUN_FLOW)
    const more = allowRule(d, { kind: 'Selection' }, ['sd'])
    expect(more.permissions.data).toEqual([
      { kind: 'Selection', fields: ['mean', 'sd'], can: ['update'] },
    ])
    const added = allowRule(
      emptyDraft(),
      { collection: 'Results' },
      [],
      ['add'],
    )
    expect(added.permissions.data).toEqual([
      { collection: 'Results', can: ['add'] },
    ])
  })

  it('writes permissions with only what differs from the defaults', () => {
    const d = draft('name: A\nsteps: []\n')
    const out = parse(
      writeDraft('name: A\nsteps: []\n', {
        ...d,
        permissions: { ...d.permissions, review: true, computer: 'everything' },
      }),
    )
    expect(out.permissions).toEqual({ review: true, computer: 'everything' })
  })
})
