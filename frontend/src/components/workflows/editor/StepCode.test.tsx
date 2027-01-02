import { beforeAll, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { WorkflowFilesProvider } from '../WorkflowFiles'
import { ThemeProvider } from '../../../hooks/useTheme'
import { workflowsApi } from '../../../api/workflows'
import { StepCode, freeName, NEW_SCRIPT_LANGUAGES } from './StepCode'

vi.mock('../../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../../api/workflows')>()),
  workflowsApi: {
    files: vi
      .fn()
      .mockResolvedValue({ files: ['steps/w/other.py'], binaries: [] }),
    getScript: vi.fn().mockResolvedValue({ content: 'print(1)\n' }),
    deleteScript: vi.fn().mockResolvedValue({}),
  },
}))

function show(run: string, scripts: Record<string, string> = {}) {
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
    const { onScripts, onChange } = show('')
    fireEvent.click(screen.getByRole('button', { name: 'Python' }))
    expect(onScripts).toHaveBeenCalledWith({ 'steps/w/clean.py': '' })
    expect(onChange).toHaveBeenCalledWith('python clean.py')
  })

  it('opens the script its Run line names', async () => {
    const { onScripts } = show('python clean.py', {
      'steps/w/clean.py': 'print(1)',
    })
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

describe('a script that could not be read', () => {
  it('is said, and gives no empty box to type over it', async () => {
    vi.mocked(workflowsApi.getScript).mockRejectedValueOnce(
      new Error('The connection was lost.'),
    )
    show('python other.py')
    expect(
      await screen.findByText('The connection was lost.'),
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('Python code')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByLabelText('Python code')).toBeInTheDocument()
  })
})
