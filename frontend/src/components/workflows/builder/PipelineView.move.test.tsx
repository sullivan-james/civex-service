import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { emptyDraft, type DraftStep } from '../../../utils/workflowModel'
import { flowOf } from '../../../utils/workflowFlow'
import { PipelineView } from './PipelineView'
import { renderIn } from '../../../test/render'

vi.mock('../../../api/records', async (original) => ({
  ...(await original<typeof import('../../../api/records')>()),
  recordsApi: { counts: vi.fn().mockResolvedValue({}) },
}))

const run = (id: string, gets: Record<string, string> = {}): DraftStep => ({
  id,
  uses: '',
  config: {},
  gets,
  gives: { [`${id}_out`]: { kind: 'table' } },
  condition: '',
  run: 'x',
})

describe('moving a step', () => {
  it('is refused past a step it uses or that uses it, with the reason', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    const steps = [run('a'), run('b', { x: 'a_out' }), run('c')]
    const draft = { ...emptyDraft(), name: 'W', schema: 'r', steps }
    const onMove = vi.fn()
    renderIn(
      <PipelineView
        draft={draft}
        kind="Rec"
        plugins={[]}
        flows={flowOf(draft, [])}
        needs={() => false}
        startNeeds={false}
        focus={null}
        onFocus={() => {}}
        base="/w"
        content=""
        scripts={{}}
        schemas={[]}
        onMove={onMove}
      />,
      { theme: true },
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'More for step 2' }))
    // step 2 uses step 1's result: it can't go above it
    expect(screen.getByRole('menuitem', { name: /Move up/ })).toBeDisabled()
    expect(screen.getByText('gets a_out from step 1')).toBeInTheDocument()
    await user.click(screen.getByRole('menuitem', { name: /Move down/ }))
    expect(onMove).toHaveBeenCalledWith(1, 1)
  })
})

describe('after a step is moved', () => {
  it('keeps the keyboard on that step', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    function Host() {
      const [steps, setSteps] = useState([run('a'), run('b'), run('c')])
      const draft = { ...emptyDraft(), name: 'W', schema: 'r', steps }
      return (
        <PipelineView
          draft={draft}
          kind="Rec"
          plugins={[]}
          flows={flowOf(draft, [])}
          needs={() => false}
          startNeeds={false}
          focus={null}
          onFocus={() => {}}
          base="/w"
          content=""
          scripts={{}}
          schemas={[]}
          onMove={(i, by) => {
            const next = [...steps]
            next.splice(i + by, 0, ...next.splice(i, 1))
            setSteps(next)
          }}
        />
      )
    }
    renderIn(<Host />, { theme: true })
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'More for step 1' }))
    await user.click(screen.getByRole('menuitem', { name: /Move down/ }))
    expect(
      screen.getByRole('button', { name: 'More for step 2' }),
    ).toHaveFocus()
  })
})
