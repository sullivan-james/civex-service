import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient } from '@tanstack/react-query'
import type { RunRow } from '../../api/workflows'
import {
  RunsBar,
  noteRunsStarted,
  runProgressText,
  runStateText,
} from './RunsBar'
import { renderIn } from '../../test/render'

vi.mock('../../hooks/useFeatures', () => ({
  useHasFeature: () => () => true,
}))
const list = vi.hoisted(() => vi.fn())
const cancel = vi.hoisted(() => vi.fn())
vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  runsApi: { list, cancel },
}))

const run = (over: Partial<RunRow>): RunRow =>
  ({
    id: 'r1',
    workflow: 'Classify whistles',
    status: 'running',
    trigger: 'manual',
    batch_size: 120,
    created_at: '2026-12-01T10:00:00Z',
    started_at: null,
    finished_at: null,
    duration_seconds: null,
    error: null,
    log: null,
    url: null,
    ...over,
  }) as RunRow

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const invalidate = vi.spyOn(qc, 'invalidateQueries')
  renderIn(<RunsBar />, { client: qc })
  return { qc, invalidate }
}

beforeEach(() => {
  sessionStorage.clear()
  list.mockReset()
  cancel.mockReset()
})

describe('a run that ended before the page opened', () => {
  it('still shows one of yours that just finished, for a while', async () => {
    const now = new Date().toISOString()
    list.mockResolvedValue([
      run({ status: 'completed', mine: true, finished_at: now }),
      run({ id: 'r2', status: 'completed', mine: false, finished_at: now }),
      run({
        id: 'r3',
        status: 'completed',
        mine: true,
        finished_at: '2026-12-01T10:00:00Z',
      }),
    ])
    show()
    expect(await screen.findByText('Classify whistles')).toBeInTheDocument()
    expect(screen.getAllByText('Classify whistles')).toHaveLength(1)
  })
})

describe('changes waiting for approval', () => {
  it('shows a run of yours held for review, with Approve, Reject and Review', async () => {
    list.mockResolvedValue([
      run({ status: 'review', mine: true, held_count: 10 }),
      run({ id: 'r2', status: 'review', mine: false, held_count: 3 }),
      run({ id: 'r3', status: 'review', mine: true, held_count: 5 }),
    ])
    show()
    // One row for the workflow, however many of its runs hold changes.
    expect(
      await screen.findByText(/15 changes wait for your approval/),
    ).toBeInTheDocument()
    expect(screen.queryByText(/3 changes/)).toBeNull()
    expect(
      screen.getByRole('button', { name: 'Approve all' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Reject all' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Review Classify whistles' }),
    ).toBeInTheDocument()
  })
})

describe('the words for a run', () => {
  it('names each state and the progress', () => {
    expect(runStateText(run({ status: 'pending' }))).toBe('Queued')
    expect(
      runStateText(run({ status: 'pending', stage: 'waiting_for_runner' })),
    ).toBe('Waiting for a runner')
    expect(runStateText(run({ stage: 'no_runner' }))).toBe(
      'No runner is online',
    )
    expect(runStateText(run({ stage: 'preparing' }))).toBe('Setting up')
    expect(runStateText(run({}))).toBe('Running')
    expect(runStateText(run({ status: 'cancelled' }))).toBe('Stopped')
    expect(
      runStateText(run({ status: 'completed', not_allowed_count: 4 })),
    ).toBe('Done · 4 not saved')
    expect(runStateText(run({ status: 'completed', warning_count: 1 }))).toBe(
      'Done · 1 warning',
    )
    expect(
      runProgressText(
        run({ stage: 'gathering', preparing_done: 300, preparing_total: 571 }),
      ),
    ).toBe('300 of 571 records read')
    expect(runProgressText(run({ done: 37, total: 120, failed: 2 }))).toBe(
      '37 of 120 records · 2 failed',
    )
    expect(
      runProgressText(run({ chunks_done: 1, chunks_total: 5, total: 120 })),
    ).toBe('chunk 2 of 5')
  })
})

describe('the runs bar', () => {
  it('shows nothing when no run of yours is going', async () => {
    list.mockResolvedValue([
      run({ mine: false }),
      run({ id: 'old', status: 'failed', mine: true }),
    ])
    show()
    await waitFor(() => expect(list).toHaveBeenCalled())
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('picks up a run of yours that is still going, with Stop and a link to it', async () => {
    list.mockResolvedValue([
      run({ mine: true, stage: 'preparing', done: 0, total: 120 }),
    ])
    cancel.mockResolvedValue(run({ status: 'cancelled' }))
    show()
    const bar = await screen.findByRole('region', { name: 'Activity' })
    expect(bar).toHaveTextContent(
      'Classify whistles · Setting up · 0 of 120 records',
    )
    expect(bar).toHaveTextContent('1 running')
    expect(
      screen.getByRole('progressbar', { name: 'Classify whistles progress' }),
    ).toHaveAttribute('aria-valuemax', '120')
    expect(
      screen.getByRole('link', { name: 'View Classify whistles' }),
    ).toHaveAttribute('href', '/runs/r1')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Stop' }))
    expect(cancel).toHaveBeenCalledWith('r1')
  })

  it('shows a run started here while it is going, where nobody says whose it is', async () => {
    list.mockResolvedValue([run({ id: 'local', status: 'pending' })])
    const { qc } = show()
    await waitFor(() => expect(list).toHaveBeenCalled())
    expect(screen.queryByRole('status')).toBeNull()
    // Started from the menu after the bar was drawn.
    noteRunsStarted(['local'])
    await qc.invalidateQueries({ queryKey: ['hosted-runs'] })
    expect(
      await screen.findByRole('region', { name: 'Activity' }),
    ).toHaveTextContent('Queued')
  })

  it('counts what is going on, keeps a failed run until it is closed, and caps the rows at three', async () => {
    noteRunsStarted(['a', 'b', 'c', 'd'])
    list.mockResolvedValue([
      run({ id: 'a' }),
      run({ id: 'b', status: 'pending' }),
      run({ id: 'c', status: 'pending', stage: 'waiting_for_runner' }),
      run({ id: 'd', status: 'failed' }),
    ])
    show()
    expect(await screen.findByText('3 running')).toBeInTheDocument()
    expect(screen.getByText('1 failed')).toBeInTheDocument()
    const user = userEvent.setup()
    expect(screen.getAllByRole('link', { name: /^View/ })).toHaveLength(3)
    await user.click(screen.getByRole('button', { name: 'Show all (1 more)' }))
    await user.click(
      screen.getAllByRole('button', { name: 'Close Classify whistles' })[3],
    )
    expect(screen.queryByText('1 failed')).toBeNull()
  })

  it('hides the whole card with Hide', async () => {
    noteRunsStarted(['a', 'b', 'c', 'd'])
    list.mockResolvedValue(
      ['a', 'b', 'c', 'd'].map((id) => run({ id, status: 'pending' })),
    )
    show()
    await userEvent
      .setup()
      .click(await screen.findByRole('button', { name: 'Hide' }))
    expect(screen.queryByRole('region', { name: 'Activity' })).toBeNull()
  })

  it('closes a run that is still going, and it stays closed', async () => {
    noteRunsStarted(['g'])
    list.mockResolvedValue([run({ id: 'g', status: 'running' })])
    const { qc } = show()
    await userEvent
      .setup()
      .click(
        await screen.findByRole('button', { name: 'Close Classify whistles' }),
      )
    expect(screen.queryByRole('region', { name: 'Activity' })).toBeNull()
    list.mockResolvedValue([run({ id: 'g', status: 'failed' })])
    await qc.invalidateQueries({ queryKey: ['hosted-runs'] })
    expect(screen.queryByRole('region', { name: 'Activity' })).toBeNull()
  })

  it('shows a failed run in red on its own, the card stays plain', async () => {
    noteRunsStarted(['f'])
    list.mockResolvedValue([run({ id: 'f', status: 'failed' })])
    show()
    const bar = await screen.findByRole('region', { name: 'Activity' })
    expect(bar).not.toHaveClass('bg-danger-subtle')
    expect(bar.querySelector('.bg-danger-subtle')).not.toBeNull()
    expect(
      screen.getByRole('link', { name: 'View Classify whistles' }),
    ).toHaveAttribute('href', '/runs/f')
  })
})

describe('what goes wrong in the bar', () => {
  it('says why a run could not be stopped', async () => {
    list.mockResolvedValue([run({ mine: true })])
    cancel.mockRejectedValue(new Error('It could not be reached.'))
    noteRunsStarted(['r1'])
    show()
    await userEvent
      .setup()
      .click(await screen.findByRole('button', { name: /^(Stop|Cancel)/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'It could not be reached.',
    )
  })

  it('hides runs that hold changes too', async () => {
    list.mockResolvedValue([
      run({ status: 'review', mine: true, held_count: 10 }),
    ])
    show()
    await userEvent
      .setup()
      .click(await screen.findByRole('button', { name: 'Hide' }))
    expect(screen.queryByRole('region', { name: 'Activity' })).toBeNull()
  })
})
