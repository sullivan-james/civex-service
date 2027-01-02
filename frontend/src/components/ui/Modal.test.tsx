import { useState } from 'react'
import { expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Menu } from './Menu'
import { Modal, ModalHeader } from './Modal'

function Rename({ onClose }: { onClose: () => void }) {
  return (
    <Modal onClose={onClose}>
      <ModalHeader onClose={onClose}>Rename</ModalHeader>
      <input autoFocus aria-label="Name" />
    </Modal>
  )
}

function FromMenu() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Menu
        button={<button>More</button>}
        items={[{ label: 'Rename', onClick: () => setOpen(true) }]}
      />
      {open && <Rename onClose={() => setOpen(false)} />}
    </>
  )
}

it('gives the focus to the control that asks for it, and back to the menu it came from', async () => {
  render(<FromMenu />)
  await userEvent.click(screen.getByRole('button', { name: 'More' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Rename' }))
  expect(screen.getByLabelText('Name')).toHaveFocus()
  await userEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.getByRole('button', { name: 'More' })).toHaveFocus()
})
