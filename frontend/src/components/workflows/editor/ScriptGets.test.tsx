import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ScriptGets } from './RunStepFields'

describe('ScriptGets', () => {
  it('shows what the script was given in the last test, never a secret', async () => {
    render(
      <ScriptGets
        lang="python"
        secrets={['TOKEN']}
        given={{ CIVEX_RECORDS: '/work/in/records.jsonl', TOKEN: 'x' }}
      />,
    )
    await userEvent.click(screen.getByText('What your script gets'))
    expect(
      screen.getByText('Last test: /work/in/records.jsonl'),
    ).toBeInTheDocument()
    expect(screen.queryByText('Last test: x')).toBeNull()
    expect(screen.getByText('os.environ["CIVEX_OUT"]')).toBeInTheDocument()
  })
})
