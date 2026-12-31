import { useState } from 'react'
import { expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SegmentedControl } from './SegmentedControl'

function Choice() {
  const [value, setValue] = useState('a')
  return (
    <SegmentedControl
      label="View"
      value={value}
      onChange={setValue}
      options={[
        { value: 'a', label: 'A' },
        { value: 'b', label: 'B', disabled: 'Not here' },
        { value: 'c', label: 'C' },
      ]}
    />
  )
}

it('is one stop for Tab, and the arrow keys choose', async () => {
  render(<Choice />)
  await userEvent.tab()
  expect(screen.getByRole('radio', { name: 'A' })).toHaveFocus()
  await userEvent.keyboard('{ArrowRight}')
  expect(screen.getByRole('radio', { name: 'C' })).toHaveFocus()
  expect(screen.getByRole('radio', { name: 'C' })).toBeChecked()
  await userEvent.tab()
  expect(document.body).toHaveFocus()
})
