import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StartRunForm } from './StartRunForm'
import type { Workflow } from '../../api/workflows'
import { renderIn } from '../../test/render'

const runFiles = vi.hoisted(() => vi.fn())
vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  workflowsApi: { run: runFiles, runWithFiles: runFiles },
}))
vi.mock('../../hooks/useFeatures', () => ({
  useFeatures: () => new Set(['server_path_import']),
  useHasFeature: () => () => true,
}))
// Its buttons have no type, so inside a form they would send it.
vi.mock('../settings/FolderBrowser', async () => {
  const { Button } = await import('../ui')
  return { FolderBrowser: () => <Button>Up one folder</Button> }
})

describe('choosing a folder for a run', () => {
  it('does not start the run', async () => {
    const user = userEvent.setup()
    const workflow = {
      name: 'w',
      inputs: {
        scans: { type: 'files', label: 'Scans', description: null },
      },
    } as unknown as Workflow
    const { container } = renderIn(
      <StartRunForm
        workflow={workflow}
        recordId="r1"
        onStarted={() => {}}
        onCancel={() => {}}
      />,
    )
    await user.click(
      screen.getByRole('button', { name: 'choose a folder on this computer' }),
    )
    const up = screen.getByRole('button', { name: 'Up one folder' })
    expect(container.querySelector('form')).not.toContainElement(up)
    await user.click(up)
    expect(runFiles).not.toHaveBeenCalled()
  })
})
