import { describe, expect, it } from 'vitest'
import { useEffect, useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { WorkflowDraft } from '../../../utils/workflowModel'
import { AsksSection } from './AsksSection'

const box: { draft: WorkflowDraft | null } = { draft: null }
function Host({ start }: { start: WorkflowDraft }) {
  const [draft, setDraft] = useState(start)
  useEffect(() => {
    box.draft = draft
  }, [draft])
  return (
    <AsksSection
      draft={draft}
      infos={[]}
      onChange={(patch) => setDraft((d) => ({ ...d, ...patch }))}
    />
  )
}

const draft = {
  inputs: [],
  steps: [
    {
      id: 'save',
      uses: 'civex/save',
      config: {},
      gets: {},
      gives: {},
      condition: 'value > 3 and values_2 < 1',
    },
  ],
} as unknown as WorkflowDraft

const latest = () => box.draft as WorkflowDraft

describe('AsksSection', () => {
  it('adds a value; its key follows the label, and so do the steps reading it', async () => {
    const user = userEvent.setup()
    render(<Host start={draft} />)
    await user.click(screen.getByRole('button', { name: 'A value' }))
    latest().steps[0].gets.value = latest().inputs[0].key
    await user.type(
      screen.getByRole('textbox', { name: 'Name of the value' }),
      'Cut off',
    )
    await user.type(
      screen.getByRole('textbox', { name: 'Default for Cut off' }),
      '40',
    )
    expect(latest().inputs).toEqual([
      { key: 'cut_off', type: 'value', label: 'Cut off', default: 40 },
    ])
    expect(latest().steps[0].gets.value).toBe('cut_off')
    // its mention in the step's `if:` follows too, not others
    expect(latest().steps[0].condition).toBe('cut_off > 3 and values_2 < 1')
    await user.click(screen.getByRole('button', { name: 'Remove Cut off' }))
    expect(latest().inputs).toEqual([])
  })

  it('asks for files, with no default to give', async () => {
    const user = userEvent.setup()
    render(<Host start={draft} />)
    await user.click(screen.getByRole('button', { name: 'Files' }))
    expect(latest().inputs).toEqual([
      { key: 'files', type: 'files', label: '' },
    ])
    expect(screen.queryByText('default')).toBeNull()
  })
})

describe('a default typed digit by digit', () => {
  it('can be a small decimal', async () => {
    const start = {
      ...draft,
      inputs: [{ key: 'cut', type: 'value', label: 'Cut', default: null }],
    } as unknown as WorkflowDraft
    render(<Host start={start} />)
    const box = screen.getByRole('textbox', { name: 'Default for Cut' })
    await userEvent.type(box, '0.05')
    expect(box).toHaveValue('0.05')
    expect(latest().inputs[0]).toMatchObject({ default: 0.05 })
  })
})
