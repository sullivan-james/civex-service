import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { keysFor, livePoll, readFrames, useLiveUpdates } from './useLiveUpdates'

afterEach(() => vi.unstubAllGlobals())

function streamOf(...chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c))
      controller.close()
    },
  })
}

describe('readFrames', () => {
  it('reads data lines across chunks and skips comments', async () => {
    const seen: unknown[] = []
    await readFrames(
      streamOf(
        'retry: 1000\ndata: [{"type":"hello"}]\n\n: .\n\nda',
        'ta: [{"type":"run","id":"a"}]\n\n',
      ),
      (events) => seen.push(events),
    )
    expect(seen).toEqual([[{ type: 'hello' }], [{ type: 'run', id: 'a' }]])
  })
})

describe('keysFor', () => {
  it('maps each change to the queries it makes stale', () => {
    expect(keysFor({ type: 'run', id: 'a' })).toContain('hosted-runs')
    expect(keysFor({ type: 'records', kinds: [] })).toContain('records')
    expect(keysFor({ type: 'records', kinds: [] })).not.toContain('schemas')
    expect(keysFor({ type: 'structure', kinds: ['schema'] })).toContain(
      'schemas',
    )
    expect(keysFor({ type: 'reset' })).toContain('store')
    expect(keysFor({ type: 'hello' })).toEqual([])
  })
})

describe('useLiveUpdates', () => {
  it('makes the named queries stale and polls slowly while it is open', async () => {
    let release: () => void = () => undefined
    const held = new Promise<void>((r) => (release = r))
    const encoder = new TextEncoder()
    const body = new ReadableStream<Uint8Array>({
      async start(controller) {
        controller.enqueue(
          encoder.encode(
            'data: [{"type":"hello"},{"type":"run","id":"a"}]\n\n',
          ),
        )
        await held
        controller.close()
      },
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(body, {
            headers: { 'content-type': 'text/event-stream' },
          }),
      ),
    )
    const qc = new QueryClient()
    const refresh = vi.spyOn(qc, 'invalidateQueries')
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    )
    const { unmount } = renderHook(() => useLiveUpdates(), { wrapper })
    await waitFor(() =>
      expect(refresh).toHaveBeenCalledWith({ queryKey: ['hosted-runs'] }),
    )
    expect(refresh).not.toHaveBeenCalledWith({ queryKey: ['schemas'] })
    expect(livePoll(2000)).toBe(30_000)
    unmount()
    release()
    expect(livePoll(2000)).toBe(2000)
  })

  it('keeps polling where the server offers no stream', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{}', { status: 404 })),
    )
    const qc = new QueryClient()
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    )
    const { unmount } = renderHook(() => useLiveUpdates(), { wrapper })
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(livePoll(2000)).toBe(2000)
    unmount()
  })
})
