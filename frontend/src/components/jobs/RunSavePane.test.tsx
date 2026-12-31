import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { RunChanges, RunRow } from '../../api/workflows'
import { SavePane } from './RunSavePane'

afterEach(() => vi.unstubAllGlobals())

const save = (saved: number) => ({
  rows: [
    {
      kind: 'sample',
      collection: null,
      op: 'update',
      field: 'Name',
      saved,
      unchanged: 0,
    },
  ],
  more_rows: 0,
  saved,
  unchanged: 0,
})

const show = (run: Record<string, unknown>, changes?: unknown) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <SavePane
        run={{ id: 'r1', workflow: 'Tidy', ...run } as unknown as RunRow}
        changes={changes as RunChanges | undefined}
      />
    </QueryClientProvider>,
  )

describe('SavePane', () => {
  it('says what was saved: a run made here says it itself', () => {
    show({ status: 'completed', save: save(3) })
    expect(screen.getByText('Saved 3 changes')).toBeInTheDocument()
    expect(screen.getByText('sample · Name')).toBeInTheDocument()
  })

  it('takes a host’s count over all its records', () => {
    show({ status: 'completed' }, { save: save(40) })
    expect(screen.getByText('Saved 40 changes')).toBeInTheDocument()
  })

  it('says so when there was nothing to save, or a failed run saved nothing', () => {
    show({ status: 'completed' }).unmount()
    show({ status: 'failed' })
    expect(screen.getByText('Nothing saved.')).toBeInTheDocument()
  })

  it('lists what approving it could not save', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              not_allowed: [
                { name: 'A1', kind: 'sample', reason: 'was deleted' },
              ],
            }),
            { headers: { 'Content-Type': 'application/json' } },
          ),
      ),
    )
    show({ status: 'completed', save: save(1), not_allowed_count: 1 })
    await userEvent.click(screen.getByText('Not saved: 1 change'))
    expect(await screen.findByText('was deleted')).toBeInTheDocument()
  })

  it('while saving: how far, a bar, and what it has saved so far', () => {
    show({
      status: 'running',
      stage: 'running',
      steps: [{ step_id: 'a', status: 'completed' }],
      saving_progress: { done: 1200, total: 5000, save: save(1200) },
    })
    expect(
      screen.getByText('Saving 1,200 of 5,000 records'),
    ).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toBeInTheDocument()
    expect(screen.getByText('1,200')).toBeInTheDocument()
  })
})
