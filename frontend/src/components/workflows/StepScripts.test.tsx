import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { workflowsApi } from '../../api/workflows'
import { StepScripts } from './StepScripts'
import { saveScripts } from '../../utils/stepScripts'

vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  workflowsApi: { getScript: vi.fn(), saveScript: vi.fn() },
}))

const YAML = 'steps:\n  - id: a\n    run:\n      script: steps/clean.py\n'

beforeEach(() => {
  vi.mocked(workflowsApi.getScript).mockResolvedValue({
    path: 'steps/clean.py',
    content: 'print(1)\n',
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
})
