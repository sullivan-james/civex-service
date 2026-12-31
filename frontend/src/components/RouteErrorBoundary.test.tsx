import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, useLocation } from 'react-router'
import { renderIn } from '../test/render'
import { AppErrorBoundary, RouteErrorBoundary } from './RouteErrorBoundary'

beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
})
afterEach(() => vi.restoreAllMocks())

function Page({ message }: { message: string }) {
  const { search } = useLocation()
  if (search === '?tab=bad') throw new Error(message)
  return <p>the page</p>
}

function renderPage(message: string) {
  renderIn(
    <>
      <Link to="/x?tab=good">other tab</Link>
      <RouteErrorBoundary>
        <Page message={message} />
      </RouteErrorBoundary>
    </>,
    { at: '/x?tab=bad' },
  )
}

describe('a page that fails', () => {
  it('says so with a way out, and is drawn again at another address', async () => {
    renderPage('broken thing')
    expect(screen.getByRole('alert')).toHaveTextContent('broken thing')
    expect(screen.getByRole('link', { name: 'Go to Home' })).toHaveAttribute(
      'href',
      '/',
    )
    await userEvent.click(screen.getByRole('link', { name: 'other tab' }))
    expect(screen.getByText('the page')).toBeInTheDocument()
  })

  it('explains code that could not be fetched, without the browser’s words', () => {
    renderPage(
      'Failed to fetch dynamically imported module: http://x/assets/a-1.js',
    )
    expect(screen.getByRole('alert')).toHaveTextContent(/may have been updated/)
    expect(screen.getByRole('alert')).not.toHaveTextContent(/assets/)
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument()
  })
})

it('an error around the pages leaves a message, not a blank window', () => {
  renderIn(
    <AppErrorBoundary>
      <Page message="broken bar" />
    </AppErrorBoundary>,
    { at: '/x?tab=bad' },
  )
  expect(screen.getByRole('alert')).toHaveTextContent(/civex can’t be shown/)
})
