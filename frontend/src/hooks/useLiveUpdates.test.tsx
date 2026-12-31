import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { keysFor, livePoll, useLiveUpdates } from './useLiveUpdates'
import { Providers } from '../test/render'
import { onFetch } from '../test/server'

afterEach(() => vi.unstubAllGlobals())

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
    onFetch(
      async () =>
        new Response(body, {
          headers: { 'content-type': 'text/event-stream' },
        }),
    )
    const qc = new QueryClient()
    const refresh = vi.spyOn(qc, 'invalidateQueries')
    const wrapper = ({ children }: { children: ReactNode }) => (
      <Providers client={qc}>{children}</Providers>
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
    onFetch(async () => new Response('{}', { status: 404 }))
    const qc = new QueryClient()
    const wrapper = ({ children }: { children: ReactNode }) => (
      <Providers client={qc}>{children}</Providers>
    )
    const { unmount } = renderHook(() => useLiveUpdates(), { wrapper })
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(livePoll(2000)).toBe(2000)
    unmount()
  })
})

describe('a stream that is lost', () => {
  const start = () => {
    const qc = new QueryClient()
    const refresh = vi.spyOn(qc, 'invalidateQueries')
    const wrapper = ({ children }: { children: ReactNode }) => (
      <Providers client={qc}>{children}</Providers>
    )
    return { refresh, ...renderHook(() => useLiveUpdates(), { wrapper }) }
  }
  /** One that opens and then never says anything. */
  const silent = (signal?: AbortSignal | null) =>
    new Response(
      new ReadableStream<Uint8Array>({
        start(controller) {
          signal?.addEventListener('abort', () =>
            controller.error(new DOMException('Aborted', 'AbortError')),
          )
        },
      }),
      { headers: { 'content-type': 'text/event-stream' } },
    )

  afterEach(() => vi.useRealTimers())

  it('is opened again when nothing is heard on it for too long', async () => {
    vi.useFakeTimers()
    const fetch = onFetch((_url, init) => silent(init?.signal))
    const { unmount } = start()
    await vi.advanceTimersByTimeAsync(60_000)
    expect(fetch).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(15_000)
    expect(fetch).toHaveBeenCalledTimes(2)
    unmount()
    await vi.advanceTimersByTimeAsync(200_000)
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('reads everything again once it is back after a refusal', async () => {
    vi.useFakeTimers()
    let asked = 0
    onFetch((_url, init) =>
      asked++ === 0
        ? new Response('{}', { status: 502 })
        : silent(init?.signal),
    )
    const { refresh, unmount } = start()
    await vi.advanceTimersByTimeAsync(5_000)
    expect(asked).toBe(2)
    expect(refresh).toHaveBeenCalledWith({ queryKey: ['store'] })
    unmount()
  })
})
