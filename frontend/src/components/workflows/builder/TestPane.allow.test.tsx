import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { TestOutcome } from './TestPane'
import { permissionGaps } from '../../../utils/permissionGaps'

const result = {
  ok: true,
  steps: [],
  changes: [],
  would_start: {},
  error: null,
  log: null,
  save: {
    rows: [
      {
        kind: 'Selection',
        collection: null,
        op: 'update',
        field: 'mean',
        saved: 0,
        not_allowed: 30,
        unchanged: 0,
        reason: 'Selection: can’t edit',
      },
      {
        kind: 'Selection',
        collection: null,
        op: 'update',
        field: 'peak',
        saved: 0,
        not_allowed: 26,
        unchanged: 0,
        reason: 'Selection: can’t edit',
      },
    ],
    more_rows: 0,
    saved: 0,
    not_allowed: 56,
    unchanged: 0,
  },
}

vi.mock('../Sample', () => ({
  runKey: () => 'k',
  useSample: () => ({ last: { key: 'k', step: null, result } }),
}))
vi.mock('../Outcome', () => ({
  Outcome: ({ summary }: { summary: string }) => <p>{summary}</p>,
}))

describe('a test that changed what Permissions does not allow', () => {
  it('says how many and offers Allow these', async () => {
    const onAllow = vi.fn()
    render(
      <TestOutcome content="" scripts={{}} plugins={[]} onAllow={onAllow} />,
    )
    expect(
      screen.getByText('Would change nothing · 56 changes not allowed.'),
    ).toBeInTheDocument()
    await userEvent
      .setup()
      .click(screen.getByRole('button', { name: 'Allow these' }))
    expect(onAllow).toHaveBeenCalledOnce()
  })

  it('turns the refused rows into one rule per kind', () => {
    expect(permissionGaps(result as never)).toEqual([
      {
        step: null,
        kind: 'Selection',
        collection: undefined,
        fields: ['mean', 'peak'],
        ops: ['update'],
      },
    ])
  })
})
