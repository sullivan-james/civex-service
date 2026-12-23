import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ScriptFiles } from './RunStepFields'

describe('ScriptFiles', () => {
  it('says where each port is, and how a secret is read', async () => {
    render(
      <ScriptFiles
        lang="python"
        io={{
          gets: [{ name: 'calls', kind: 'table' }],
          gives: [
            { name: 'plots', kind: 'files' },
            { name: 'count', kind: 'value' },
          ],
        }}
        secrets={['TOKEN']}
      />,
    )
    await userEvent.click(screen.getByText('Where your script finds things'))
    for (const text of [
      'in/calls.csv',
      'out/plots',
      'out/count.txt',
      'os.environ["TOKEN"]',
    ])
      expect(screen.getByText(text)).toBeInTheDocument()
  })
})
