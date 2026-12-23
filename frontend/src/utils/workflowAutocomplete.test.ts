import { describe, it, expect } from 'vitest'
import { STEP_INFOS } from '../test/stepInfos'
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
    labels: getSuggestions(ctx, STEP_INFOS, text, names).map((s) => s.label),
  }
}

const ABOVE = `format: 2
name: w
inputs:
  cutoff:
    type: value
steps:
  - id: read
    uses: civex/records
    gives: { calls: records }
`

describe('completing a workflow', () => {
  it('offers the kinds for a trigger’s and a setting’s schema', () => {
    expect(at('triggers:\n  record_created:\n    schema: |').labels).toEqual([
      'encounter',
      'calibration',
    ])
    expect(
      at(
        ABOVE +
          '  - id: s\n    uses: civex/save\n    config:\n      schema: enc|',
      ).labels,
    ).toEqual(['encounter'])
  })

  it('offers the steps there are, and the settings of the one used', () => {
    expect(at('steps:\n  - id: s\n    uses: civex/t|').labels).toEqual([
      'civex/table',
    ])
    expect(
      at(ABOVE + '  - id: s\n    uses: civex/save\n    config:\n      file_f|'),
    ).toEqual({ kind: 'config-key', labels: ['file_field'] })
  })

  it('offers what is given above for gets, however it is written', () => {
    const s = ABOVE + '  - id: s\n    run: ls\n'
    expect(at(s + '    gets: [|')).toEqual({
      kind: 'port',
      labels: ['cutoff', 'calls'],
    })
    expect(at(s + '    gets: {rows: c|').labels).toEqual(['cutoff', 'calls'])
    expect(at(s + '    gets:\n      rows: ca|').labels).toEqual(['calls'])
    expect(at(s + '    gets:\n      - cu|').labels).toEqual(['cutoff'])
    // Nothing is above the first step but what the workflow asks for.
    expect(at(ABOVE + '    gets: [|').labels).toEqual(['cutoff'])
  })

  it('offers nothing where no name is being typed', () => {
    expect(at(ABOVE + '  - id: s\n    run: echo|').kind).toBeNull()
  })
})
