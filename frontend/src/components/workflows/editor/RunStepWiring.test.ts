import { describe, expect, it } from 'vitest'
import { giveLine, isShell } from './RunStepWiring'

describe('giveLine', () => {
  it('gives the exact line for each kind, each its own name in $CIVEX_OUT', () => {
    expect(giveLine('file', 'audio')).toBe(
      'civex file put "$CIVEX_RECORD_ID" audio <path>',
    )
    expect(giveLine('table', 'rows')).toContain('"$CIVEX_OUT/rows.csv"')
    expect(giveLine('value', 'total')).toBe('echo <value> > "$CIVEX_OUT/total"')
    expect(giveLine('files', 'parts')).toContain('"$CIVEX_OUT/parts/"')
  })

  it('changes records with the civex helpers, never a hand-written file', () => {
    expect(giveLine('update', 'score')).toBe(
      'civex records set "$CIVEX_RECORD_ID" score=<value>',
    )
    expect(giveLine('create', 'sample')).toBe(
      'civex records create sample <field>=<value>',
    )
    for (const k of ['update', 'file', 'create'] as const)
      expect(giveLine(k, 'x')).not.toMatch(/set\.json|changes\.json/)
  })

  it('offers the lines only to shell steps', () => {
    expect(isShell({})).toBe(true)
    expect(isShell({ file: 'run.sh' })).toBe(true)
    expect(isShell({ file: 'clean.py' })).toBe(false)
  })
})
