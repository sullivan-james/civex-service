import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import type { WorkflowJob } from '../../api/workflows'
import { WorkflowHealth } from './WorkflowHealth'

const rerun = vi.fn()
let jobs: Partial<WorkflowJob>[] = []
let failure: Error | null = null

vi.mock('../../hooks/useWorkflows', () => ({
  useJobsPaged: () => ({
    jobs: failure ? { error: failure } : { data: jobs, error: null },
  }),
  useRerunJob: () => ({
    mutateAsync: rerun,
    isPending: false,
    error: null,
  }),
}))

const job = (over: Partial<WorkflowJob>): Partial<WorkflowJob> => ({
  id: 'j',
  status: 'completed',
  error: null,
  started_at: null,
  finished_at: null,
  affected_records: [],
  ...over,
})

function renderIt() {
  render(
    <MemoryRouter initialEntries={['/w']}>
      <Routes>
        <Route path="/w" element={<WorkflowHealth workflow="w" />} />
        <Route path="/runs/:id" element={<p>run page</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => rerun.mockReset())

describe('Needs attention', () => {
  it('re-runs the failed run and opens the new one', async () => {
    jobs = [
      job({
        id: 'bad',
        status: 'failed',
        error: 'boom',
        created_at: '2026-02-01',
      }),
    ]
    rerun.mockResolvedValue({ id: 'new' })
    renderIt()
    await userEvent.click(screen.getByRole('button', { name: 'Re-run' }))
    expect(rerun).toHaveBeenCalledWith('bad')
    await waitFor(() =>
      expect(screen.getByText('run page')).toBeInTheDocument(),
    )
  })

  it('is shown only for a failure newer than the last success', () => {
    jobs = [
      job({ id: 'ok', status: 'completed', created_at: '2026-02-02' }),
      job({
        id: 'bad',
        status: 'failed',
        error: 'boom',
        created_at: '2026-02-01',
      }),
    ]
    renderIt()
    expect(screen.queryByText('Needs attention')).toBeNull()
  })

  it('is hidden while a re-run of it is queued or running', () => {
    jobs = [
      job({ id: 'again', status: 'running', created_at: '2026-02-02' }),
      job({
        id: 'bad',
        status: 'failed',
        error: 'boom',
        created_at: '2026-02-01',
      }),
    ]
    renderIt()
    expect(screen.queryByText('Needs attention')).toBeNull()
  })
})

describe('runs that could not be read', () => {
  it('are not said to be none', () => {
    failure = new Error('The connection was lost.')
    renderIt()
    failure = null
    expect(screen.getByRole('alert')).toHaveTextContent(
      'The connection was lost.',
    )
    expect(screen.queryByText(/Not run yet/)).toBeNull()
  })
})
