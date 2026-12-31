import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { SaveRows } from './SaveRows'
import { saveLine } from '../../api/saveStage'

const row = (field: string, saved: number, unchanged: number) => ({
  kind: 'Selection',
  collection: 'calls',
  op: 'update',
  field,
  saved,
  unchanged,
})

describe('the save stage', () => {
  it('lists only the fields that would change', () => {
    render(
      <SaveRows
        stage={{
          rows: [row('freq_endup', 1, 0), row('freq_max', 0, 1)],
          more_rows: 0,
          saved: 1,
          unchanged: 1,
        }}
        trial
      />,
    )
    expect(
      screen.getByRole('region', { name: 'Would save' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Selection · freq_endup')).toBeInTheDocument()
    expect(screen.queryByText('Selection · freq_max')).toBeNull()
  })

  it('says it in a line', () => {
    const stage = { rows: [], more_rows: 0, saved: 3, unchanged: 2 }
    expect(saveLine(stage)).toBe('Saved 3 changes · 2 unchanged')
    expect(saveLine({ ...stage, saved: 0 }, true)).toBe('2 unchanged')
    expect(saveLine({ ...stage, saved: 0, unchanged: 0 })).toBe(
      'Saved 0 changes',
    )
  })
})
