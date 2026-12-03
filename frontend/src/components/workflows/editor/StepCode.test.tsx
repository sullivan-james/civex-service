import { beforeAll, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { WorkflowFilesProvider } from '../WorkflowFiles'
import { ThemeProvider } from '../../../hooks/useTheme'
import { StepCode, freeName, NEW_SCRIPT_LANGUAGES } from './StepCode'
import type { DraftRun } from '../../../utils/workflowModel'

vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: {
    files: vi.fn().mockResolvedValue({ files: [], binaries: [] }),
    getScript: vi.fn().mockResolvedValue({ content: 'print(1)\n' }),
    deleteScript: vi.fn().mockResolvedValue({}),
  },
}))

const base: DraftRun = { command: '', files: [] }

function show(run: DraftRun, scripts: Record<string, string> = {}) {
  const onScripts = vi.fn()
  const onChange = vi.fn()
  render(
    <ThemeProvider>
      <WorkflowFilesProvider workflow="w" scripts={scripts}>
        <StepCode
          id="clean"
          run={run}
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

describe('a command step', () => {
  it('offers New script in R, Python and shell, and fills Run', () => {
    const { onScripts, onChange } = show(base)
    fireEvent.click(screen.getByRole('button', { name: 'Python' }))
    expect(onScripts).toHaveBeenCalledWith({ 'steps/w/clean.py': '' })
    expect(onChange).toHaveBeenCalledWith({
      command: 'python clean.py',
      files: [],
    })
  })

  it('opens the script its Run line names', async () => {
    const { onScripts } = show(
      { ...base, command: 'python clean.py' },
      { 'steps/w/clean.py': 'print(1)' },
    )
    expect(await screen.findByText('clean.py')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Python' })).toBeNull()
    expect(onScripts).not.toHaveBeenCalled()
  })

  it('names a new script so it takes no other file’s name', () => {
    const py = NEW_SCRIPT_LANGUAGES.find((l) => l.id === 'python')!
    expect(freeName('clean', py, [])).toBe('clean.py')
    expect(freeName('clean', py, ['clean.py'])).toBe('clean-2.py')
  })
})
