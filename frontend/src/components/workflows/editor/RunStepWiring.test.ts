import { describe, expect, it } from 'vitest'
import { giveLine } from './RunStepWiring'

describe('giveLine', () => {
  it('gives the exact line for each kind', () => {
    expect(giveLine('file', 'audio')).toBe(
      'civex file put "$CIVEX_RECORD_ID" audio <path>',
    )
    expect(giveLine('table', 'rows')).toContain('$CIVEX_OUT/tables/rows.csv')
    expect(giveLine('value', 'total')).toBe('civex output total=<value>')
  })
})
