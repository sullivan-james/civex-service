import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { SaveRows } from './SaveRows'
import { notAllowedTail, wouldDo } from '../../utils/stepGave'
import { saveLine, saveOf, type SaveStage } from '../../api/saveStage'

const stage: SaveStage = {
  rows: [
    {
      kind: 'Selection',
      collection: 'calls',
      op: 'update',
      field: 'dc_mean',
      saved: 0,
      not_allowed: 56,
      unchanged: 0,
      reason: "Selection: can't edit",
    },
  ],
  more_rows: 0,
  saved: 0,
  not_allowed: 56,
  unchanged: 0,
}

describe('the save stage', () => {
  it('agrees with the test summary', () => {
    const result = { changes: [], save: stage }
    expect(`${wouldDo(result.changes)}${notAllowedTail(saveOf(result))}.`).toBe(
      'Would change nothing · 56 changes not allowed.',
    )
    expect(notAllowedTail(null)).toBe('')
  })

  it('says per field what was saved and why the rest was not', () => {
    render(<SaveRows stage={stage} trial />)
    expect(
      screen.getByRole('region', { name: 'Would save' }),
    ).toBeInTheDocument()
    expect(screen.getByText('56 not allowed')).toBeInTheDocument()
    expect(screen.getByText('Selection · dc_mean')).toBeInTheDocument()
    expect(screen.getByText("(Selection: can't edit)")).toBeInTheDocument()
  })

  it('a run says Saved', () => {
    expect(saveLine({ ...stage, saved: 3, not_allowed: 0, unchanged: 2 })).toBe(
      'Saved 3 changes · 2 unchanged',
    )
    expect(saveLine({ ...stage, saved: 0, not_allowed: 0 })).toBe(
      'Saved 0 changes',
    )
  })
})
