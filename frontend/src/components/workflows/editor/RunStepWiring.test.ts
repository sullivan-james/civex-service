import { describe, expect, it } from 'vitest'
import { giveLine } from './RunStepWiring'

describe('giveLine', () => {
  it('gives the exact line for each kind, each its own name in $CIVEX_OUT', () => {
    expect(giveLine('file', 'audio')).toBe(
      'civex file put "$CIVEX_RECORD_ID" audio <path>',
    )
    expect(giveLine('table', 'rows')).toContain('"$CIVEX_OUT/rows.csv"')
    expect(giveLine('value', 'total')).toBe('echo <value> > "$CIVEX_OUT/total"')
    expect(giveLine('files', 'parts')).toContain('"$CIVEX_OUT/parts/"')
  })
})
