import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import RunArtifacts from './RunArtifacts'

afterEach(() => vi.unstubAllGlobals())

describe('RunArtifacts', () => {
  it('shows nothing without artifacts', () => {
    const { container } = render(<RunArtifacts runId="r1" artifacts={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('lists them and downloads one from the host address as a zip', async () => {
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        calls.push(String(input))
        return new Response('zip', { status: 200 })
      }),
    )
    URL.createObjectURL = () => 'blob:x'
    URL.revokeObjectURL = () => undefined
    render(
      <RunArtifacts
        runId="r1"
        artifacts={[{ name: 'report', size: 2048, url: '/hub/dl/report' }]}
      />,
    )
    expect(screen.getByText('report')).toBeInTheDocument()
    expect(screen.getByText('2.0 KB')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Download' }))
    await waitFor(() => expect(calls).toEqual(['/hub/dl/report']))
  })

  it('without a url downloads from the job', async () => {
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        calls.push(String(input))
        return new Response('x', { status: 404 })
      }),
    )
    render(<RunArtifacts runId="r 1" artifacts={[{ name: 'a', size: 1 }]} />)
    await userEvent.click(screen.getByRole('button', { name: 'Download' }))
    await waitFor(() =>
      expect(calls[0]).toMatch(/\/api\/jobs\/r%201\/artifacts\/a$/),
    )
    expect(await screen.findByText('Download failed')).toBeInTheDocument()
  })
})
