import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { workflowsApi } from '../../api/workflows'
import { StepScripts } from './StepScripts'
import { saveScripts } from '../../utils/stepScripts'

vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  workflowsApi: { getScript: vi.fn(), saveScript: vi.fn(), files: vi.fn() },
}))

const YAML = 'steps:\n  - id: a\n    run:\n      script: steps/clean.py\n'

beforeEach(() => {
  vi.mocked(workflowsApi.getScript).mockResolvedValue({
    path: 'steps/clean.py',
    content: 'print(1)\n',
  })
  vi.mocked(workflowsApi.files).mockResolvedValue({
    folder: 'steps/w/',
    files: ['steps/w/tools/make.py'],
  })
  vi.mocked(workflowsApi.saveScript).mockResolvedValue({
    path: 'x',
    content: '',
  })
})

describe('StepScripts', () => {
  it('shows the saved file, and reports an edit so the preview can use it', async () => {
    const onChange = vi.fn()
    render(<StepScripts content={YAML} scripts={{}} onChange={onChange} />)
    const box = await screen.findByLabelText('Script steps/clean.py')
    await waitFor(() =>
      expect((box as HTMLTextAreaElement).value).toBe('print(1)\n'),
    )
    fireEvent.change(box, { target: { value: 'print(2)\n' } })
    expect(onChange).toHaveBeenCalledWith({ 'steps/clean.py': 'print(2)\n' })
  })

  it('shows nothing for a workflow with no script step', () => {
    const { container } = render(
      <StepScripts content="steps: []" scripts={{}} onChange={() => {}} />,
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

  it("lists the workflow's files, opens one to edit, and adds a new one", async () => {
    vi.mocked(workflowsApi.getScript).mockResolvedValue({
      path: 'steps/w/tools/make.py',
      content: 'print(7)\n',
    })
    const onChange = vi.fn()
    render(
      <StepScripts
        content="steps: []"
        scripts={{}}
        onChange={onChange}
        workflow="w"
      />,
    )
    fireEvent.click(await screen.findByText('tools/make.py'))
    const box = await screen.findByLabelText('Script steps/w/tools/make.py')
    await waitFor(() =>
      expect((box as HTMLTextAreaElement).value).toBe('print(7)\n'),
    )
    fireEvent.click(screen.getByText('New file'))
    fireEvent.change(screen.getByLabelText('File name'), {
      target: { value: 'requirements.txt' },
    })
    fireEvent.click(screen.getByText('Add'))
    expect(onChange).toHaveBeenCalledWith({ 'steps/w/requirements.txt': '' })
  })
})
