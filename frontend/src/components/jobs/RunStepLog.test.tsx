import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import RunStepLog from './RunStepLog'

describe('RunStepLog', () => {
  it('shows a step output and what the host did for it', async () => {
    render(
      <RunStepLog
        steps={[
          {
            step_id: 'install',
            status: 'completed',
            duration_seconds: 4,
            log: ['Successfully installed pandas'],
            notes: ['cache restored'],
          },
          { step_id: 'fit', status: 'pending', duration_seconds: 0 },
        ]}
      />,
    )
    await userEvent.click(screen.getByRole('button', { name: /install/ }))
    expect(screen.getByLabelText('install output')).toHaveTextContent(
      'Successfully installed pandas',
    )
    expect(screen.getByText('cache restored')).toBeInTheDocument()
    expect(screen.getByText('Waiting')).toBeInTheDocument()
  })

  it('opens a failed step by itself', () => {
    render(
      <RunStepLog
        steps={[
          {
            step_id: 'fit',
            status: 'failed',
            duration_seconds: 1,
            log: ['boom'],
          },
        ]}
      />,
    )
    expect(screen.getByLabelText('fit output')).toHaveTextContent('boom')
  })
})
