import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, MemoryRouter, Route, Routes } from 'react-router'
import { useLeaveGuard } from './useLeaveGuard'

function Editor({ dirty }: { dirty: boolean }) {
  const question = useLeaveGuard(dirty, '/wf')
  return (
    <>
      <Link to="/wf?tab=runs">Runs tab</Link>
      <Link to="/wf/start">Start part</Link>
      <Link to="/elsewhere">Elsewhere</Link>
      {question}
    </>
  )
}

function page(dirty: boolean) {
  render(
    <MemoryRouter initialEntries={['/wf']}>
      <Routes>
        <Route path="/wf/*" element={<Editor dirty={dirty} />} />
        <Route path="/elsewhere" element={<p>Gone</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('useLeaveGuard', () => {
  it('asks before following a link away, and Stay stays', async () => {
    page(true)
    await userEvent.click(screen.getByText('Elsewhere'))
    expect(
      screen.getByText('You have unsaved changes. Leave without saving?'),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Stay' }))
    expect(screen.queryByText('Gone')).toBeNull()
    expect(screen.getByText('Elsewhere')).toBeInTheDocument()
  })

  it('Leave goes on', async () => {
    page(true)
    await userEvent.click(screen.getByText('Elsewhere'))
    await userEvent.click(screen.getByRole('button', { name: 'Leave' }))
    expect(await screen.findByText('Gone')).toBeInTheDocument()
  })

  it('asks nothing when saved, and the browser is asked only while unsaved', async () => {
    page(false)
    const e = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(e)
    expect(e.defaultPrevented).toBe(false)
    await userEvent.click(screen.getByText('Elsewhere'))
    expect(await screen.findByText('Gone')).toBeInTheDocument()
  })

  it('a tab of the same page is not leaving; closing the tab asks', async () => {
    page(true)
    const e = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(e)
    expect(e.defaultPrevented).toBe(true)
    await userEvent.click(screen.getByText('Runs tab'))
    await userEvent.click(screen.getByText('Start part'))
    expect(screen.queryByText(/Leave without saving/)).toBeNull()
  })
})
