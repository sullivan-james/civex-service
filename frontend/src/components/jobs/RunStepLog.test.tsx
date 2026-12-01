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

  it('says the wait for a runner and the getting ready apart from the step time', () => {
    render(
      <RunStepLog
        steps={[
          {
            step_id: 'fit',
            status: 'completed',
            duration_seconds: 5,
            waited_seconds: 40,
            prepared_seconds: 12,
          },
          {
            step_id: 'quick',
            status: 'completed',
            duration_seconds: 2,
            waited_seconds: 0.2,
          },
        ]}
      />,
    )
    expect(screen.getByText('5s')).toBeInTheDocument()
    expect(
      screen.getByText('waited 40s for a runner · prepared in 12s'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/waited 0s/)).not.toBeInTheDocument()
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
