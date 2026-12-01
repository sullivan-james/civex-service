import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StartRunForm } from './StartRunForm'
import type { Workflow } from '../../api/workflows'

const run = vi.hoisted(() => vi.fn())
const uploadBatch = vi.hoisted(() => vi.fn())
vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  workflowsApi: { run },
}))
vi.mock('../../api/files', async (original) => ({
  ...(await original<typeof import('../../api/files')>()),
  filesApi: { uploadBatch },
}))
vi.mock('../../hooks/useFeatures', () => ({
  useFeatures: () => new Set(['hosted_runs']),
  useHasFeature: () => () => false,
}))

const ref = {
  sha256: 'a'.repeat(64),
  filename: 'a.csv',
  size: 1,
  volume: 'default',
}

describe('StartRunForm on a host', () => {
  it('stores the chosen files first, then starts the run naming them', async () => {
    uploadBatch.mockResolvedValue({ files: [ref] })
    run.mockResolvedValue({ id: 'r1' })
    const onStarted = vi.fn()
    const workflow = {
      name: 'w',
      inputs: {
        scans: { type: 'files', label: 'Contour Files', description: null },
      },
    } as unknown as Workflow
    render(
      <QueryClientProvider client={new QueryClient()}>
        <StartRunForm
          workflow={workflow}
          recordId="r1"
          onStarted={onStarted}
          onCancel={() => {}}
        />
      </QueryClientProvider>,
    )
    await userEvent.upload(
      screen.getByLabelText(/Contour Files: choose files/),
      new File(['x'], 'a.csv'),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Run' }))
    await waitFor(() => expect(onStarted).toHaveBeenCalled())
    expect(uploadBatch).toHaveBeenCalledOnce()
    expect(run).toHaveBeenCalledWith('w', 'r1', {}, { scans: [ref] })
  })
})
