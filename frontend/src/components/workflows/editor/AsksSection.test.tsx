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
      onChange={(patch) => setDraft((d) => ({ ...d, ...patch }))}
    />
  )
}

const draft = {
  inputs: [],
  steps: [
    {
      id: 'save',
      plugin: 'civex.set_fields@1',
      config: { fields: { note: 'over __input__.value', n: 1 } },
      inputs: {},
      condition: '__input__.value > 3 and __input__.values_2 < 1',
    },
  ],
} as unknown as WorkflowDraft

const latest = () => box.draft as WorkflowDraft

describe('AsksSection', () => {
  it('adds a value; its key follows the label, and so do the steps reading it', async () => {
    const user = userEvent.setup()
    render(<Host start={draft} />)
    await user.click(screen.getByRole('button', { name: /A value to ask for/ }))
    latest().steps[0].inputs.value = `__input__.${latest().inputs[0].key}`
    await user.type(screen.getByRole('textbox', { name: 'Value' }), 'Cut off')
    await user.type(
      screen.getByRole('textbox', { name: 'Default for Cut off' }),
      '40',
    )
    expect(latest().inputs).toEqual([
      { key: 'cut_off', type: 'value', label: 'Cut off', default: 40 },
    ])
    expect(latest().steps[0].inputs.value).toBe('__input__.cut_off')
    // its mentions in the step's `if:` and settings follow too, not others
    expect(latest().steps[0].condition).toBe(
      '__input__.cut_off > 3 and __input__.values_2 < 1',
    )
    expect(latest().steps[0].config).toEqual({
      fields: { note: 'over __input__.cut_off', n: 1 },
    })
    await user.click(screen.getByRole('button', { name: 'Remove Cut off' }))
    expect(latest().inputs).toEqual([])
  })
})
