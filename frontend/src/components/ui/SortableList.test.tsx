import { useState } from 'react'
import { expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SortableList } from './SortableList'

function List() {
  const [items, setItems] = useState(['one', 'two'])
  return (
    <SortableList
      label="Order"
      items={items}
      getKey={(i) => i}
      getLabel={(i) => i}
      onReorder={setItems}
      renderItem={(i) => i}
      moveButtons="always"
    />
  )
}

it('keeps the focus on the row moved to the end, where its button switches off', async () => {
  render(<List />)
  await userEvent.click(screen.getByRole('button', { name: 'Move one down' }))
  expect(screen.getByRole('button', { name: 'Move one up' })).toHaveFocus()
})
