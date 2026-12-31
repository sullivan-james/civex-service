import { readEvents } from '../lib/sse'
import { useEffect } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { apiUrl, hostFetch } from '../utils/host'

/** What the server says changed (`GET /api/live`): never the data itself. */
export type LiveEvent =
  | { type: 'hello' | 'bye' | 'reset' | 'transfer' }
  | { type: 'records'; kinds: string[]; ids?: string[] }
  | { type: 'structure'; kinds: string[] }
  | { type: 'run'; id: string }

// The queries each kind of change makes stale (by their first key part).
const RECORD_KEYS = [
  'records',
  'record',
  'record-counts',
  'records-exist',
  'record-sync',
  'audit',
  'analytics',
  'notes',
]
const STRUCTURE_KEYS = [
  ...RECORD_KEYS,
  'schemas',
  'collections',
  'views',
  'all-views',
  'dashboard',
  'releases',
]
const RUN_KEYS = [
  'run',
  'hosted-runs',
  'run-records',
  'run-changes',
  'run-step',
  'jobs',
  'automation',
  'logs',
]
const TRANSFER_KEYS = ['store']
const ALL_KEYS = [...STRUCTURE_KEYS, ...RUN_KEYS, ...TRANSFER_KEYS]

/** The query keys `event` makes stale. */
export function keysFor(event: LiveEvent): string[] {
  switch (event.type) {
    case 'records':
      return RECORD_KEYS
    case 'structure':
      return STRUCTURE_KEYS
    case 'run':
      return RUN_KEYS
    case 'transfer':
      return TRANSFER_KEYS
    case 'reset':
      return ALL_KEYS
    default:
      return []
  }
}

// -- whether the stream is up (the polls slow down while it is) --------------

let connected = false
const listeners = new Set<() => void>()
const runListeners = new Set<(id: string) => void>()

function setConnected(value: boolean): void {
  if (connected === value) return
  connected = value
  for (const l of listeners) l()
}

/** How often to poll something: `fast` while the page is not told of changes,
 * `whenLive` (a safety net) while it is. For `refetchInterval`, which asks
 * again after each fetch. */
export function livePoll(fast: number, whenLive = 30_000): number {
  return connected ? Math.max(fast, whenLive) : fast
}

/** Called with a run's id each time the server says it changed (for waits
 * that are not queries). Returns the way to stop. */
export function onRunChanged(listener: (id: string) => void): () => void {
  runListeners.add(listener)
  return () => runListeners.delete(listener)
}

// -- invalidating, at most about once a THROTTLE_MS per key ------------------

const THROTTLE_MS = 500

function throttled(qc: QueryClient) {
  const last = new Map<string, number>()
  const waiting = new Map<string, ReturnType<typeof setTimeout>>()
  const run = (key: string) => {
    last.set(key, Date.now())
    void qc.invalidateQueries({ queryKey: [key] })
  }
  const touch = (key: string) => {
    if (waiting.has(key)) return
    const since = Date.now() - (last.get(key) ?? 0)
    if (since >= THROTTLE_MS) {
      run(key)
      return
    }
    waiting.set(
      key,
      setTimeout(() => {
        waiting.delete(key)
        run(key)
      }, THROTTLE_MS - since),
    )
  }
  const stop = () => {
    for (const t of waiting.values()) clearTimeout(t)
    waiting.clear()
  }
  return { touch, stop }
}

// After a failure, wait this long before trying again (doubling to the most).
const RETRY_FIRST_MS = 1_000
const RETRY_MOST_MS = 60_000
// A server that cannot carry them: ask again after this long (polling meanwhile).
const UNAVAILABLE_MS = 5 * 60_000
// The server says something every 20 seconds, if only that it is there. This
// long without a word and the connection is gone, though the browser may not
// have noticed (the computer slept, the network changed).
const SILENT_MS = 70_000

/** Keeps one stream of what changes in the project open while the page is
 * visible, and makes the queries it names stale. Mounted once, at the app's
 * root; the pages keep their own queries as they are. */
export function useLiveUpdates(): void {
  const qc = useQueryClient()
  useEffect(() => {
    if (
      typeof ReadableStream === 'undefined' ||
      typeof document === 'undefined'
    )
      return
    const keys = throttled(qc)
    let stopped = false
    let abort: AbortController | null = null
    let timer: ReturnType<typeof setTimeout> | null = null
    let failures = 0
    // Whether changes may have gone untold since the last stream (it failed,
    // or the page was hidden): then the next one starts by reading again.
    let missed = false

    const handle = (events: LiveEvent[]) => {
      for (const event of events) {
        if (event.type === 'run') for (const l of runListeners) l(event.id)
        for (const key of keysFor(event)) keys.touch(key)
      }
    }

    const later = (ms: number) => {
      if (stopped) return
      timer = setTimeout(() => {
        timer = null
        void open()
      }, ms)
    }

    const open = async () => {
      if (stopped || abort || document.visibilityState === 'hidden') return
      const controller = new AbortController()
      abort = controller
      let wait = RETRY_FIRST_MS
      let silent = false
      let watch: ReturnType<typeof setTimeout> | undefined
      const heard = () => {
        clearTimeout(watch)
        watch = setTimeout(() => {
          silent = true
          controller.abort()
        }, SILENT_MS)
      }
      try {
        heard()
        const response = await hostFetch(apiUrl('/live'), {
          headers: { Accept: 'text/event-stream' },
          signal: controller.signal,
          cache: 'no-store',
        })
        const type = response.headers.get('content-type') ?? ''
        if (!response.ok || !response.body || !type.includes('event-stream')) {
          // Not offered here (yet): keep polling, ask again much later.
          wait =
            response.status === 503 || response.status === 404
              ? UNAVAILABLE_MS
              : Math.min(RETRY_FIRST_MS * 2 ** failures++, RETRY_MOST_MS)
          missed = true
          return
        }
        failures = 0
        setConnected(true)
        if (missed) handle([{ type: 'reset' }])
        let bye = false
        for await (const events of readEvents<LiveEvent[]>(
          response.body,
          heard,
        )) {
          if (!Array.isArray(events)) continue
          if (events.some((e) => e.type === 'bye')) bye = true
          handle(events)
        }
        // The server ends it every few minutes, saying so: open the next at
        // once (the gap is one round trip). Cut off: read again when back.
        missed = !bye
        wait = bye ? 0 : RETRY_FIRST_MS
      } catch {
        missed = true
        if (controller.signal.aborted && !silent) return
        wait = Math.min(RETRY_FIRST_MS * 2 ** failures++, RETRY_MOST_MS)
      } finally {
        clearTimeout(watch)
        if (abort === controller) abort = null
        setConnected(false)
        if (!controller.signal.aborted || silent) later(wait)
      }
    }

    const close = () => {
      if (abort) missed = true
      abort?.abort()
      abort = null
      setConnected(false)
    }

    const onVisibility = () => {
      if (document.visibilityState === 'hidden') {
        close()
      } else if (!abort && !timer) {
        void open()
      } else if (timer && failures === 0) {
        clearTimeout(timer)
        timer = null
        void open()
      }
    }

    // Back on the network: no need to sit out the wait.
    const onOnline = () => {
      if (!timer) return
      clearTimeout(timer)
      timer = null
      void open()
    }

    document.addEventListener('visibilitychange', onVisibility)
    window.addEventListener('online', onOnline)
    void open()
    return () => {
      stopped = true
      document.removeEventListener('visibilitychange', onVisibility)
      window.removeEventListener('online', onOnline)
      if (timer) clearTimeout(timer)
      keys.stop()
      close()
    }
  }, [qc])
}
