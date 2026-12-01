import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import {
  ChangesSummary,
  changesSentence,
  type KindChanges,
} from './ChangesSummary'

const kinds: KindChanges[] = [
  {
    kind: 'Selection',
    created: 14,
    updated: 0,
    deleted: 0,
    files: 0,
    fields: ['Score'],
    rows: [
      {
        record: null,
        name: null,
        op: 'create',
        values: { Score: { old: null, new: '0.9' } },
      },
    ],
  },
  {
    kind: 'Recording',
    created: 0,
    updated: 1,
    deleted: 1,
    files: 2,
    fields: ['Status'],
    rows: [
      {
        record: 'r1',
        name: 'Dawn',
        op: 'update',
        values: { Status: { old: 'new', new: 'done' } },
      },
      { record: 'r2', name: 'Dusk', op: 'delete', values: {} },
    ],
  },
]

describe('changesSentence', () => {
  it('says what changes in plain words', () => {
    expect(changesSentence(kinds)).toBe(
      'Creates 14 Selection records · Updates Status on 1 Recording · Attaches 2 files · Deletes 1 Recording',
    )
    expect(changesSentence([])).toBe('')
  })

  it('names at most three fields', () => {
    const k = {
      ...kinds[1],
      fields: ['a', 'b', 'c', 'd', 'e'],
      deleted: 0,
      files: 0,
    }
    expect(changesSentence([k], true)).toBe(
      'Updated a, b, c and 2 more on 1 Recording',
    )
  })
})

describe('ChangesSummary', () => {
  it('opens a table per kind with old → new', async () => {
    render(
      <MemoryRouter>
        <ChangesSummary kinds={kinds} />
      </MemoryRouter>,
    )
    expect(screen.queryByRole('table')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'View' }))
    const rec = screen.getByRole('table', { name: 'Changes to Recording' })
    expect(within(rec).getByText('new → done')).toBeInTheDocument()
    expect(within(rec).getByText('Deleted')).toBeInTheDocument()
    const sel = screen.getByRole('table', { name: 'Changes to Selection' })
    expect(within(sel).getByText('0.9')).toBeInTheDocument()
    expect(screen.queryByText(/changes\.json|\{/)).toBeNull()
  })
})
