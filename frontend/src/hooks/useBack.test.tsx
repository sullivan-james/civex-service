import { afterEach, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { BrowserRouter, useLocation, useNavigate } from 'react-router'
import { useBack } from './useBack'

function Page() {
  const back = useBack('/list')
  const navigate = useNavigate()
  const { pathname, search } = useLocation()
  return (
    <>
      <p>
        at {pathname}
        {search}
      </p>
      <button onClick={() => void navigate('?tab=b', { replace: true })}>
        tab
      </button>
      <button onClick={back}>Cancel</button>
    </>
  )
}

afterEach(() => window.history.replaceState(null, '', '/'))

it('goes to the fallback from a page opened by its link, though its address was changed since', async () => {
  window.history.replaceState(null, '', '/edit')
  render(
    <BrowserRouter>
      <Page />
    </BrowserRouter>,
  )
  await userEvent.click(screen.getByRole('button', { name: 'tab' }))
  expect(await screen.findByText('at /edit?tab=b')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(await screen.findByText('at /list')).toBeInTheDocument()
})
