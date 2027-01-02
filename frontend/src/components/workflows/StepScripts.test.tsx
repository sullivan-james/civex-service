import { describe, it, expect, vi, beforeEach, beforeAll } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { workflowsApi } from '../../api/workflows'
import { ThemeProvider } from '../../hooks/useTheme'
import { StepScripts } from './StepScripts'
import { WorkflowFilesProvider } from './WorkflowFiles'
import { saveScripts } from '../../utils/stepScripts'

vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  workflowsApi: {
    getScript: vi.fn(),
    saveScript: vi.fn(),
    deleteScript: vi.fn(),
    files: vi.fn(),
    uploadFile: vi.fn(),
    downloadFile: vi.fn(),
  },
}))

beforeAll(() => {
  window.matchMedia ??= ((q: string) => ({
    matches: false,
    media: q,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

beforeEach(() => {
  vi.mocked(workflowsApi.getScript).mockResolvedValue({
    path: 'steps/w/tools/make.py',
    content: 'print(7)\n',
  })
  vi.mocked(workflowsApi.files).mockResolvedValue({
    folder: 'steps/w/',
    files: ['steps/w/tools/make.py', 'steps/w/main.c'],
    binaries: [
      { path: 'steps/w/lib/tool.jar', size: 3 * 1024 * 1024, version: 1 },
    ],
  })
  vi.mocked(workflowsApi.deleteScript).mockResolvedValue(undefined)
  vi.mocked(workflowsApi.saveScript).mockResolvedValue({
    path: 'x',
    content: '',
  })
})

function renderIt(onChange = vi.fn(), scripts = {}) {
  render(
    <ThemeProvider>
      <WorkflowFilesProvider workflow="w" scripts={scripts}>
        <StepScripts
          content="steps: []"
          scripts={scripts}
          onChange={onChange}
          workflow="w"
        />
      </WorkflowFilesProvider>
    </ThemeProvider>,
  )
  return onChange
}

describe('StepScripts', () => {
  it('shows nothing for a workflow with no script step and no folder', () => {
    const { container } = render(
      <ThemeProvider>
        <WorkflowFilesProvider scripts={{}}>
          <StepScripts content="steps: []" scripts={{}} onChange={() => {}} />
        </WorkflowFilesProvider>
      </ThemeProvider>,
    )
    expect(container.firstChild).toBeNull()
  })

  it('saves the edited scripts', async () => {
    await saveScripts({ 'steps/clean.py': 'x\n' })
    expect(workflowsApi.saveScript).toHaveBeenCalledWith(
      'steps/clean.py',
      'x\n',
    )
  })

  it("lists the workflow's files, opens one in a tab, and adds a new one", async () => {
    const onChange = renderIt()
    fireEvent.click(await screen.findByRole('button', { name: 'main.c' }))
    expect(
      screen.getAllByRole('button', { name: 'main.c' }).length,
    ).toBeGreaterThan(1) // the list and its tab
    fireEvent.click(screen.getByRole('button', { name: 'New file' }))
    fireEvent.change(screen.getByLabelText('File name'), {
      target: { value: 'util.h' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    expect(onChange).toHaveBeenCalledWith({ 'steps/w/util.h': '' })
  })

  it('removes a file after asking', async () => {
    const onChange = renderIt()
    fireEvent.click(await screen.findByRole('button', { name: 'main.c' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    const deletes = await screen.findAllByRole('button', { name: 'Delete' })
    fireEvent.click(deletes[deletes.length - 1])
    await waitFor(() =>
      expect(workflowsApi.deleteScript).toHaveBeenCalledWith('steps/w/main.c'),
    )
    expect(onChange).toHaveBeenCalled()
  })

  it('shows a file that is not text as an item to download, replace or delete, not an editor', async () => {
    renderIt()
    fireEvent.click(
      await screen.findByRole('button', { name: /lib\/tool\.jar/ }),
    )
    expect(
      await screen.findByText(/is not editable text \(3\.0 MB\)/),
    ).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Download' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Replace' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Delete' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Rename' })).toBeNull()
    expect(
      screen.queryByLabelText(/Script steps\/w\/lib\/tool\.jar/),
    ).toBeNull()
  })

  it('uploads a chosen file at its name in the workflow folder and says a limit in MB', async () => {
    vi.mocked(workflowsApi.uploadFile).mockRejectedValueOnce(
      new Error('Files in a workflow can be up to 100 MB'),
    )
    renderIt()
    await screen.findByRole('button', { name: /make\.py/ })
    const file = new File([new Uint8Array(4)], 'model.bin')
    fireEvent.change(screen.getByLabelText('Upload a file'), {
      target: { files: [file] },
    })
    await waitFor(() =>
      expect(workflowsApi.uploadFile).toHaveBeenCalledWith(
        'steps/w/model.bin',
        file,
      ),
    )
    expect(await screen.findByRole('alert')).toHaveProperty(
      'textContent',
      'Files in a workflow can be up to 100 MB',
    )
  })
})

describe('a file that could not be read', () => {
  it('is said, with a way to try again, and never opened as empty', async () => {
    vi.mocked(workflowsApi.getScript).mockRejectedValueOnce(
      new Error('The connection was lost.'),
    )
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: 'main.c' }))
    expect(await screen.findByText('The connection was lost.')).toBeTruthy()
    expect(screen.queryByLabelText('Script steps/w/main.c')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByLabelText('Script steps/w/main.c')).toBeTruthy()
  })
})

describe('the name of a file that is there already', () => {
  it('opens that file, not an empty one, when typed for a new file', async () => {
    const onChange = renderIt()
    await screen.findByRole('button', { name: 'main.c' })
    fireEvent.click(screen.getByRole('button', { name: 'New file' }))
    fireEvent.change(screen.getByLabelText('File name'), {
      target: { value: 'main.c' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    expect(await screen.findByLabelText('Script steps/w/main.c')).toBeTruthy()
    expect(onChange).not.toHaveBeenCalled()
  })
})
