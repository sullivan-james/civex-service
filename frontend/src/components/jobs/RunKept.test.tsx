import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { RunKept as Kept } from '../../api/workflows'
import RunKept from './RunKept'

afterEach(() => vi.unstubAllGlobals())

const show = (kept: Kept[]) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RunKept runId="r 1" kept={kept} />
    </QueryClientProvider>,
  )

describe('RunKept', () => {
  it('shows nothing when nothing is kept', () => {
    expect(show([]).container).toBeEmptyDOMElement()
  })

  it('downloads one, or says why it could not', async () => {
    const fetched = vi.fn(
      async (_url: RequestInfo | URL) =>
        new Response(JSON.stringify({ detail: 'No longer here.' }), {
          status: 404,
        }),
    )
    vi.stubGlobal('fetch', fetched)
    show([{ step: 's', port: 'plots', kind: 'files', files: 3, size: 2048 }])
    expect(screen.getByText('3 files · 2.0KB')).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole('button', { name: 'Download plots' }),
    )
    expect(await screen.findByText('No longer here.')).toBeInTheDocument()
    await waitFor(() =>
      expect(String(fetched.mock.calls[0][0])).toMatch(
        /\/api\/runs\/r%201\/kept\/plots$/,
      ),
    )
  })
})
