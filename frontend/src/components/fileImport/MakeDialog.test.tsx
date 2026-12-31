import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { Schema } from '../../api/schemas'
import { MakeDialog } from './MakeDialog'

const clip = { name: 'clip', label: null, fields: [] } as unknown as Schema

it('does not make a kind there is already', async () => {
  const user = userEvent.setup()
  const onMake = vi.fn()
  render(
    <MakeDialog
      schemas={[clip]}
      kinds={null}
      named={[]}
      items={[]}
      onClose={() => {}}
      onMake={onMake}
    />,
  )
  const name = screen.getByLabelText('Name')
  await user.type(name, 'Clip')
  expect(screen.getByText('There is a kind called that.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Use it' })).toBeDisabled()
  await user.type(name, 's')
  await user.click(screen.getByRole('button', { name: 'Use it' }))
  expect(onMake).toHaveBeenCalledTimes(1)
})
