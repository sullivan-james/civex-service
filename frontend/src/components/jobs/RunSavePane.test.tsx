import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { RunChanges, RunRow } from '../../api/workflows'
import { SavePane } from './RunSavePane'
import { renderIn } from '../../test/render'
import { json, onFetch } from '../../test/server'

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
  renderIn(
    <SavePane
      run={{ id: 'r1', workflow: 'Tidy', ...run } as unknown as RunRow}
      changes={changes as RunChanges | undefined}
    />,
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
    onFetch(async () =>
      json({
        not_allowed: [{ name: 'A1', kind: 'sample', reason: 'was deleted' }],
      }),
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

describe('what was saved, when it can’t be read', () => {
  it('is said, not taken for nothing', () => {
    renderIn(
      <SavePane
        run={{ id: 'r1', status: 'completed' } as unknown as RunRow}
        changes={undefined}
        error={new Error('The connection was lost.')}
      />,
    )
    expect(screen.getByRole('alert')).toHaveTextContent(
      'The connection was lost.',
    )
    expect(screen.queryByText('Nothing to save.')).toBeNull()
  })
})
