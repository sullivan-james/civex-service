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

  it('asks a new step for its language, its environment’s first, and starts the file', () => {
    const { onScripts, onChange } = show(base, {}, 'rocker/r-ver:4.4@sha256:x')
    expect(screen.queryByRole('button', { name: 'Move to a file' })).toBeNull()
    const buttons = screen
      .getAllByRole('button')
      .map((b) => b.textContent)
      .filter((t) => ['Python', 'R', 'Node', 'Julia', 'Shell'].includes(t!))
    expect(buttons[0]).toBe('R')
    expect(buttons).not.toContain('Java')
    fireEvent.click(screen.getByRole('button', { name: 'Python' }))
    expect(onScripts).toHaveBeenCalledWith({ 'steps/w/clean.py': '' })
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ file: 'clean.py', command: 'python clean.py' }),
    )
  })

  it('takes a file name and refuses one civex cannot run', () => {
    const { onChange } = show(base)
    const name = screen.getByLabelText('File name')
    fireEvent.change(name, { target: { value: 'Main.java' } })
    expect(screen.getByText(/Run Java from a \.sh file/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Use' })).toBeDisabled()
    fireEvent.change(name, { target: { value: 'tools/fit.jl' } })
    fireEvent.click(screen.getByRole('button', { name: 'Use' }))
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        file: 'tools/fit.jl',
        command: 'julia tools/fit.jl',
      }),
    )
  })

  it('shows a file step’s code under its name, with no run line to edit', async () => {
    const { onScripts } = show(
      { ...base, file: 'clean.py', command: 'python clean.py' },
      { 'steps/w/clean.py': 'print(1)' },
    )
    expect(await screen.findByText('clean.py')).toBeInTheDocument()
    expect(screen.queryByText('More')).toBeNull()
    expect(screen.queryByLabelText('Language')).toBeNull()
    expect(onScripts).not.toHaveBeenCalled()
  })

  it('keeps the run line of a step written by hand under More', async () => {
    show(
      { ...base, command: 'python clean.py' },
      { 'steps/w/clean.py': 'print(1)' },
    )
    expect(await screen.findByText('clean.py')).toBeInTheDocument()
    expect(screen.getByText('More')).toBeInTheDocument()
  })
})
