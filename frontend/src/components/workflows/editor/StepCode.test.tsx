import { beforeAll, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { WorkflowFilesProvider } from '../WorkflowFiles'
import { ThemeProvider } from '../../../hooks/useTheme'
import { StepCode } from './StepCode'
import type { DraftRun } from '../../../utils/workflowModel'

vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: {
    files: vi.fn().mockResolvedValue({ files: [], binaries: [] }),
    getScript: vi.fn().mockResolvedValue({ content: 'print(1)\n' }),
    deleteScript: vi.fn().mockResolvedValue({}),
  },
}))

const base: DraftRun = {
  command: '',
  image: '',
  setup: [],
  files: [],
  outputs: [],
}

function show(run: DraftRun, scripts: Record<string, string> = {}, image = '') {
  const onScripts = vi.fn()
  const onChange = vi.fn()
  render(
    <ThemeProvider>
      <WorkflowFilesProvider workflow="w" scripts={scripts}>
        <StepCode
          id="clean"
          run={{ ...run, image }}
          workflowImage=""
          scripts={scripts}
          onScripts={onScripts}
          onChange={onChange}
        />
      </WorkflowFilesProvider>
    </ThemeProvider>,
  )
  return { onScripts, onChange }
}

beforeAll(() => {
  window.matchMedia ??= ((query: string) => ({
    matches: false,
    media: query,
    addEventListener() {},
    removeEventListener() {},
  })) as unknown as typeof window.matchMedia
})

describe('a commands step’s code in a file', () => {
  it('says to put inline code in a file, with no button to do it', () => {
    show({ ...base, command: 'import csv\nprint(1)' })
    expect(
      screen.getByText('Put this code in a file in the step’s folder.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Move to a file' })).toBeNull()
  })

  it('offers nothing to move for a step with no code yet, and starts in its environment’s language', () => {
    show(base, {}, 'python:3.12-slim@sha256:x')
    expect(screen.queryByRole('button', { name: 'Move to a file' })).toBeNull()
    expect(screen.getByLabelText('Language')).toHaveValue('python')
  })

  it('shows the run line under code that is in a file, and renames the file with the language', async () => {
    const { onScripts, onChange } = show(
      { ...base, command: 'python clean.py' },
      { 'steps/w/clean.py': 'print(1)' },
    )
    expect(await screen.findByText('clean.py')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Language'), {
      target: { value: 'r' },
    })
    expect(onScripts).toHaveBeenCalledWith({ 'steps/w/clean.R': 'print(1)' })
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ command: 'Rscript clean.R' }),
    )
  })
})
