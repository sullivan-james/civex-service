import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import HostedRunsPage from './HostedRunsPage'

afterEach(() => vi.unstubAllGlobals())

describe('HostedRunsPage', () => {
  it("lists the host's runs, each linking to its page", async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify([
              {
                id: 'r1',
                workflow: 'ingest',
                status: 'completed',
                trigger: 'manual',
                batch_size: 3,
                created_at: '2026-01-01T00:00:00Z',
                started_at: null,
                finished_at: null,
                duration_seconds: null,
                error: null,
                log: null,
                url: 'https://host.example/runs/r1',
              },
            ]),
            { headers: { 'Content-Type': 'application/json' } },
          ),
      ),
    )
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <HostedRunsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(await screen.findByText('ingest')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View run' })).toHaveAttribute(
      'href',
      'https://host.example/runs/r1',
    )
  })
})
