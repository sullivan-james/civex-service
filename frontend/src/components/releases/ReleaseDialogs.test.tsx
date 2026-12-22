import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToastProvider } from '../ui/ToastProvider'
import { fakeServer } from '../files/testSupport'
import type { Release } from '../../api/releases'
import { YankReleaseDialog } from './ReleaseDialogs'

afterEach(() => vi.unstubAllGlobals())

describe('YankReleaseDialog', () => {
  it('yanks only once the release name is typed, and says so', async () => {
    fakeServer({
      '/api/releases/v1/yank': (_b: unknown, m: string) =>
        new Response(
          JSON.stringify(
            m === 'GET'
              ? { files: 1, unused_files: 0, unused_bytes: 0, kept_files: 1 }
              : { name: 'v1' },
          ),
          { headers: { 'content-type': 'application/json' } },
        ),
    } as never)
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <YankReleaseDialog
            release={{ name: 'v1' } as Release}
            onClose={() => {}}
          />
        </ToastProvider>
      </QueryClientProvider>,
    )
    await screen.findByTestId('yank-plan')
    fireEvent.change(screen.getByLabelText(/Why/), {
      target: { value: 'consent' },
    })
    const yank = screen.getByRole('button', { name: 'Yank' })
    expect(yank).toBeDisabled()
    fireEvent.change(screen.getByLabelText(/type v1 to confirm/), {
      target: { value: 'v1' },
    })
    await waitFor(() => expect(yank).toBeEnabled())
    fireEvent.click(yank)
    await waitFor(() => {
      const urls = vi.mocked(fetch).mock.calls.map((c) => String(c[0]))
      expect(urls.some((u) => u.endsWith('/releases/v1/yank?confirm=v1'))).toBe(
        true,
      )
    })
  })
})
