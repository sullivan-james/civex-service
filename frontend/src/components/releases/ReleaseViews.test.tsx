import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToastProvider } from '../ui/ToastProvider'
import { fakeServer } from '../files/testSupport'
import type { Release } from '../../api/releases'
import { ReleaseViews } from './ReleaseViews'

afterEach(() => {
  vi.unstubAllGlobals()
  delete window.__CIVEX__
})

const OPTIONS = [
  {
    key: 'civex',
    label: 'Civex copy',
    line: 'The records',
    version: '1',
    default: true,
  },
  {
    key: 'bagit',
    label: 'BagIt',
    line: 'Checksums',
    version: '1.0',
    default: true,
  },
  {
    key: 'datacite',
    label: 'DataCite',
    line: 'For DOIs',
    version: '4.6',
    default: true,
  },
]

function release(over: Partial<Release> = {}): Release {
  return {
    name: 'v1',
    yanked_at: null,
    views: ['civex', 'datacite'],
    descriptions: true,
    view_options: OPTIONS,
    view_problems: { datacite: ['DataCite needs a publisher'] },
    ...over,
  } as Release
}

function show(r: Release, routes: Record<string, unknown> = {}) {
  const calls = fakeServer(routes as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <ReleaseViews release={r} />
      </ToastProvider>
    </QueryClientProvider>,
  )
  return calls
}

describe('ReleaseViews', () => {
  it('ticks the views the release offers, one line each', () => {
    show(release())
    expect(screen.getByLabelText('Civex copy')).toBeChecked()
    expect(screen.getByLabelText('BagIt')).not.toBeChecked()
    expect(screen.getByLabelText('DataCite')).toBeChecked()
  })

  it('saves the whole set, in order, when one is ticked', async () => {
    const calls = show(release(), { '/api/releases/v1': release() })
    fireEvent.click(screen.getByLabelText('BagIt'))
    await waitFor(() =>
      expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({
        views: ['civex', 'bagit', 'datacite'],
      }),
    )
  })

  it('leaves descriptions out of every format with one switch', async () => {
    const calls = show(release(), { '/api/releases/v1': release() })
    const box = screen.getByLabelText('Include field descriptions')
    expect(box).toBeChecked()
    fireEvent.click(box)
    await waitFor(() =>
      expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({
        descriptions: false,
      }),
    )
  })

  it('cannot be changed without the right to release', () => {
    show(release(), {
      '/api/me': {
        account: { name: 'you', kind: 'local', manage_url: null },
        permissions: { actions: ['read'], all: {} },
      },
    })
    return waitFor(() => expect(screen.getByLabelText('BagIt')).toBeDisabled())
  })

  it('sends changes where the host said, with the same body', async () => {
    window.__CIVEX__ = { release_writes: '/api/v1/repos/a/b/hub-releases' }
    const calls = show(release(), {
      '/api/v1/repos/a/b/hub-releases/v1': release(),
    })
    fireEvent.click(screen.getByLabelText('Include field descriptions'))
    await waitFor(() => {
      const patch = calls.find((c) => c.method === 'PATCH')
      expect(patch?.path).toBe('/api/v1/repos/a/b/hub-releases/v1')
      expect(patch?.body).toEqual({ descriptions: false })
    })
  })
})
