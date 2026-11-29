import { describe, it, expect } from 'vitest'
import {
  getAutocompleteContext,
  getSuggestions,
  type ProjectNames,
} from './workflowAutocomplete'

const names: ProjectNames = {
  collections: [{ name: 'field_data' }, { name: 'calibrations' }],
  schemas: [
    {
      name: 'encounter',
      fields: [
        { name: 'site', type: 'string' },
        { name: 'audio', type: 'file' },
      ],
    },
    {
      name: 'calibration',
      fields: [
        { name: 'site', type: 'string' },
        { name: 'curve', type: 'file' },
        { name: 'notes', type: 'text' },
      ],
    },
  ],
}

/** The suggestions where `|` is in `yaml` (the bar is removed). */
function at(yaml: string): { kind: string | null; labels: string[] } {
  const cursor = yaml.indexOf('|')
  const text = yaml.replace('|', '')
  const ctx = getAutocompleteContext(text, cursor)
  if (!ctx) return { kind: null, labels: [] }
  return {
    kind: ctx.kind,
    labels: getSuggestions(ctx, [], text, names).map((s) => s.label),
  }
}

const step = (body: string) =>
  `name: w\nsteps:\n  - id: s\n    run:\n      image: x\n${body}`

describe('names in a workflow', () => {
  it('completes record_schema and a trigger schema with the kinds', () => {
    expect(at('name: w\nrecord_schema: enc|').labels).toEqual(['encounter'])
    expect(at('triggers:\n  record_created:\n    schema: |').labels).toEqual([
      'encounter',
      'calibration',
    ])
  })

  it('completes a lookup from: with the collections', () => {
    const r = at(step('      lookup:\n        cal:\n          from: cal|'))
    expect(r).toEqual({ kind: 'collection', labels: ['calibrations'] })
  })

  it('completes context values as schema, then field of that schema', () => {
    const base = '      context:\n        where_from: '
    expect(at(step(base + 'enc|')).labels).toEqual(['encounter'])
    expect(at(step(base + 'encounter.a|')).labels).toEqual(['audio'])
    expect(at(step(base + 'calibration.|')).labels).toEqual([
      'site',
      'curve',
      'notes',
    ])
  })

  it("completes lookup where keys and file from the lookup's schema", () => {
    const lookup =
      '      lookup:\n        cal:\n          from: calibrations\n          schema: calibration\n'
    expect(
      at(step(lookup + '          where:\n            s|')).labels,
    ).toEqual(['site'])
    expect(at(step(lookup + '          file: c|')).labels).toEqual(['curve'])
  })

  it('completes {context.}, {param.} and {out.} from the step', () => {
    const body =
      '      context:\n        site: encounter.site\n      params:\n        rate: 3\n      outputs:\n        audio: wav\n      cmd:\n        - '
    expect(at(step(body + '"{context.|')).labels).toEqual(['site'])
    expect(at(step(body + '"{param.r|')).labels).toEqual(['rate'])
    expect(at(step(body + '"{out.|')).labels).toEqual(['audio'])
  })

  it('completes group_by with the context names', () => {
    const body =
      '      context:\n        site: encounter.site\n      group_by: context.|'
    expect(at(step(body)).labels).toEqual(['site'])
  })

  it('offers nothing where no name is being typed', () => {
    expect(at(step('      cmd: [echo|]')).kind).toBeNull()
  })
})
