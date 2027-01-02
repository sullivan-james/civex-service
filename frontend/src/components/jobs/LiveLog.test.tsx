import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import LiveLog from './LiveLog'
import { renderIn } from '../../test/render'

describe('LiveLog', () => {
  it('draws the last lines of a long log, and the rest when asked', async () => {
    const lines = Array.from({ length: 5000 }, (_, i) => `line ${i + 1}`)
    renderIn(<LiveLog lines={lines} />)
    expect(screen.getByText('line 5000')).toBeInTheDocument()
    expect(screen.queryByText('line 1')).toBeNull()
    await userEvent.click(
      screen.getByRole('button', { name: /Show 3.?000 earlier lines/ }),
    )
    expect(screen.getByText('line 1')).toBeInTheDocument()
  })
})
