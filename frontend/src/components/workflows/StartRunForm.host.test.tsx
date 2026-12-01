import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StartRunForm } from './StartRunForm'
import type { Workflow } from '../../api/workflows'

vi.mock('../../hooks/useFeatures', () => ({
  useFeatures: () => new Set(['hosted_runs']),
  useHasFeature: () => () => false,
}))

function show(inputs: Workflow['inputs']) {
  const workflow = { name: 'w', inputs } as unknown as Workflow
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StartRunForm
        workflow={workflow}
        recordId="r1"
        onStarted={() => {}}
        onCancel={() => {}}
      />
    </QueryClientProvider>,
  )
}

describe('StartRunForm on a host', () => {
  it('offers no file picker for files chosen at the start, and no Run', () => {
    show({
      files: { type: 'files', label: 'Contour Files', description: null },
    })
    expect(screen.getByRole('note').textContent).toMatch(
      /A field of this record/,
    )
    expect(screen.queryByLabelText(/choose files/)).toBeNull()
    expect(screen.getByRole('button', { name: 'Run' })).toBeDisabled()
  })

  it('runs a workflow that asks for no files', () => {
    show({})
    expect(screen.getByRole('button', { name: 'Run' })).toBeEnabled()
  })
})
