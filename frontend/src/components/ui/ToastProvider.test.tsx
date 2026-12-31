import { expect, it } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ApiError } from '../../api/client'
import { ToastProvider, useToast } from './ToastProvider'

function Say() {
  const toast = useToast()
  return (
    <>
      <button onClick={() => toast.error('It failed')}>fail</button>
      <button onClick={() => toast.success('Saved')}>save</button>
    </>
  )
}

const renderSay = () =>
  render(
    <ToastProvider>
      <Say />
    </ToastProvider>,
  )

it('keeps an error while newer messages come, and says the same one once', async () => {
  renderSay()
  await userEvent.click(screen.getByRole('button', { name: 'fail' }))
  await userEvent.click(screen.getByRole('button', { name: 'fail' }))
  for (let i = 0; i < 6; i++)
    await userEvent.click(screen.getByRole('button', { name: 'save' }))
  expect(screen.getAllByText('It failed')).toHaveLength(1)
})

it('tells of a refused request nobody was listening to, and of nothing else', () => {
  renderSay()
  const reject = (reason: unknown) =>
    act(() => {
      window.dispatchEvent(
        Object.assign(new Event('unhandledrejection'), { reason }),
      )
    })
  reject(new Error('a fault in the code'))
  reject(new ApiError('The name is taken', 409))
  expect(screen.getByText('The name is taken')).toBeInTheDocument()
  expect(screen.queryByText('a fault in the code')).toBeNull()
})
