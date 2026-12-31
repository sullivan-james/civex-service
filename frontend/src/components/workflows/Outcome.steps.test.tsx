import { describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import { Outcome } from './Outcome'
import type { TrialResult } from '../../api/workflows'
import { renderIn } from '../../test/render'
import { onFetch } from '../../test/server'

const result: TrialResult = {
  ok: true,
  steps: [],
  changes: [
    {
      record_id: 'r1',
      schema_name: 'doc',
      name: 'A doc',
      action: 'updated',
      fields: [
        {
          field: 'title',
          label: 'Title',
          dtype: 'string',
          before: 't',
          after: 'new',
        },
      ],
    } as unknown as TrialResult['changes'][number],
  ],
  would_start: {},
  error: null,
  log: null,
}

describe('a trial’s steps', () => {
  it('shows them as a run’s: set up once, each step on its own', async () => {
    const { default: userEvent } = await import('@testing-library/user-event')
    const trial: TrialResult = {
      ...result,
      steps: [
        {
          step_id: 'mark',
          plugin: 'run',
          status: 'success',
          inputs: { books: { kind: 'table', count: 1, columns: ['title'] } },
          outputs: {
            ports: { shelf: { kind: 'value', value: 'B-01' } },
            log: ['marked'],
            notes: ['sandbox reused'],
            setup_log: ['Collecting shelfmark'],
          },
          duration_seconds: 1,
          error: null,
          depends_on: [],
          built: {
            image: 'python:3.12',
            setup: [{ command: 'pip install shelfmark', exit_code: 0 }],
            packages: [],
            packages_more: 0,
          },
        } as TrialResult['steps'][number],
      ],
    }
    onFetch(async () => new Response('[]', { status: 200 }))
    renderIn(<Outcome result={trial} plugins={[]} />)
    const setup = screen.getByRole('region', { name: 'Setting up' })
    expect(setup).toHaveTextContent('python:3.12')
    const mark = screen.getByRole('region', { name: 'Step 1' })
    await userEvent.click(within(mark).getAllByRole('button')[0])
    expect(within(mark).getByText(/books · 1 row/)).toBeInTheDocument()
    expect(within(mark).getByText('shelf: B-01')).toBeInTheDocument()
    expect(within(mark).queryByText('sandbox reused')).toBeNull()
    vi.unstubAllGlobals()
  })
})
