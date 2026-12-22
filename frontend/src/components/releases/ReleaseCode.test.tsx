import { afterEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToastProvider } from '../ui/ToastProvider'
import { fakeServer } from '../files/testSupport'
import type { Release } from '../../api/releases'
import { MemoryRouter } from 'react-router'
import { ReleaseCode } from './ReleaseCode'

function release(over: Partial<Release> = {}): Release {
  return {
    name: 'v1',
    yanked_at: null,
    code: {
      hash: 'h1',
      files: [
        {
          name: 'steps/load.sh',
          size: 20,
          checked: true,
          flag: 'a password',
          line: 3,
          included: false,
        },
        {
          name: 'workflows/clean.yaml',
          size: 9,
          checked: true,
          flag: null,
          line: null,
          included: false,
        },
      ],
      needed: true,
      confirmed_by: null,
      confirmed_at: null,
    },
    ...over,
  } as Release
}

function show(r: Release, routes: Record<string, unknown> = {}) {
  const calls = fakeServer(routes as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ToastProvider>
          <ReleaseCode release={r} />
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return calls
}

afterEach(() => {
  delete window.__CIVEX__
})

describe('ReleaseCode', () => {
  it('lists the files, flagged ones with what was found', () => {
    show(release())
    expect(screen.getByText('steps/load.sh')).toBeInTheDocument()
    expect(
      screen.getByText('Line 3: looks like a password'),
    ).toBeInTheDocument()
    // Each file links to its text.
    expect(screen.getByText('steps/load.sh').closest('a')).toHaveAttribute(
      'href',
      '/releases/v1/code/steps/load.sh',
    )
    expect(screen.getByText('workflows/clean.yaml')).toBeInTheDocument()
  })

  it('confirms the list it showed, once ticked', async () => {
    const calls = show(release(), { '/api/releases/v1/code-review': release() })
    const confirm = screen.getByRole('button', { name: 'Confirm' })
    expect(confirm).toBeDisabled()
    fireEvent.click(screen.getByLabelText('I have looked at these files'))
    await waitFor(() => expect(confirm).toBeEnabled())
    fireEvent.click(confirm)
    await waitFor(() =>
      expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
        hash: 'h1',
        include: [],
      }),
    )
  })

  it('sends a flagged file its maker lets go', async () => {
    const calls = show(release(), { '/api/releases/v1/code-review': release() })
    fireEvent.change(screen.getByLabelText('What to do with steps/load.sh'), {
      target: { value: 'include' },
    })
    fireEvent.click(screen.getByLabelText('I have looked at these files'))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    await waitFor(() =>
      expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
        hash: 'h1',
        include: ['steps/load.sh'],
      }),
    )
  })

  it('says who looked once confirmed', () => {
    show(
      release({
        code: { ...release().code!, needed: false, confirmed_by: 'ada' },
      }),
    )
    expect(screen.getByText(/Looked at by ada/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Confirm' })).toBeNull()
  })

  it('shows nothing for a release without code', () => {
    show(release({ code: null }))
    expect(screen.queryByText('Code in this release')).toBeNull()
  })

  it('sends the confirmation where the host said, with the same body', async () => {
    window.__CIVEX__ = { release_writes: '/api/v1/repos/a/b/hub-releases' }
    const calls = show(release(), {
      '/api/v1/repos/a/b/hub-releases/v1/code-review': release(),
    })
    fireEvent.click(screen.getByLabelText('I have looked at these files'))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    await waitFor(() => {
      const post = calls.find((c) => c.method === 'POST')
      expect(post?.body).toEqual({ hash: 'h1', include: [] })
      expect(post?.path).toBe('/api/v1/repos/a/b/hub-releases/v1/code-review')
    })
  })
})
