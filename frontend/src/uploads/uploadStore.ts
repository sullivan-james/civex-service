import { useSyncExternalStore } from 'react'

/** The one list of files being added to civex, for the whole app: every file
 * input feeds it (`useFileUploads`) and the one panel (`UploadPanel`) shows it,
 * so a person sees all of it in one place however many forms started it. */

export type UploadStatus = 'queued' | 'uploading' | 'saving' | 'done' | 'failed'

export interface UploadItem {
  id: number
  batch: number
  name: string
  size: number
  loaded: number
  status: UploadStatus
  /** Why it did not go in (set with `failed`). */
  error?: string
  /** Refused for good (it will not fit): adding it again would change nothing. */
  final?: boolean
}

export interface UploadBatch {
  id: number
  /** Stops what is still going (the owner's own abort). */
  cancel: () => void
  /** Adds the files again, through the form that started them. Unset once
   * that form is gone: nothing could receive them. */
  retry?: (files: File[]) => void
  files: File[]
}

export interface UploadSnapshot {
  items: UploadItem[]
  /** Files still to go in or going in. */
  active: number
  /** Bytes of every file listed, and how many are in. */
  size: number
  loaded: number
  /** Bytes per second over the last few seconds; 0 until there is a reading. */
  rate: number
  /** Seconds left at that rate; null when it can't be told. */
  eta: number | null
  failed: number
  done: number
}

const WINDOW_MS = 8000
const empty: UploadSnapshot = {
  items: [],
  active: 0,
  size: 0,
  loaded: 0,
  rate: 0,
  eta: null,
  failed: 0,
  done: 0,
}

let items: UploadItem[] = []
const batches = new Map<number, UploadBatch>()
let samples: { at: number; loaded: number }[] = []
let snapshot: UploadSnapshot = empty
let nextItem = 1
let nextBatch = 1
let clock: () => number = () => performance.now()
const listeners = new Set<() => void>()

const isActive = (i: UploadItem) =>
  i.status === 'queued' || i.status === 'uploading' || i.status === 'saving'

function publish() {
  const loaded = items.reduce((n, i) => n + i.loaded, 0)
  const size = items.reduce((n, i) => n + i.size, 0)
  const active = items.filter(isActive).length
  const now = clock()
  if (active === 0) samples = []
  else {
    samples.push({ at: now, loaded })
    samples = samples.filter((s) => now - s.at <= WINDOW_MS)
  }
  let rate = 0
  const first = samples[0]
  if (first && now - first.at >= 1000 && loaded >= first.loaded)
    rate = ((loaded - first.loaded) / (now - first.at)) * 1000
  snapshot = {
    items,
    active,
    size,
    loaded,
    rate,
    eta: rate > 0 && active > 0 ? Math.max(0, size - loaded) / rate : null,
    failed: items.filter((i) => i.status === 'failed').length,
    done: items.filter((i) => i.status === 'done').length,
  }
  listeners.forEach((l) => l())
}

function change(
  batch: number,
  index: number,
  patch: (i: UploadItem) => UploadItem,
) {
  const mine = items.filter((i) => i.batch === batch)
  const target = mine[index]
  if (!target) return
  items = items.map((i) => (i === target ? patch(i) : i))
  publish()
}

/** What a form that adds files tells the panel as it goes. `at` is the places
 * of the files in the list it started with. */
export interface UploadTracker {
  id: number
  /** Bytes in so far of the request in flight, which carries the files at
   * `at`, and whether every byte is in and the server is saving the last. */
  progress: (at: number[], loaded: number, saving: boolean) => void
  /** Those files went in. */
  done: (at: number[]) => void
  /** The first of these did not go in, for this reason; nor did the rest. */
  stop: (at: number[], message: string) => void
  /** This file was refused before it was sent. */
  refuse: (at: number, message: string) => void
  /** The form is gone: the panel can no longer offer to try again. */
  detach: () => void
  /** Everything not in is no longer going (it was stopped). */
  cancelled: () => void
}

export function startUpload(
  files: File[],
  cancel: () => void,
  retry?: (files: File[]) => void,
): UploadTracker {
  const id = nextBatch++
  batches.set(id, { id, cancel, retry, files })
  items = [
    ...items,
    ...files.map((f): UploadItem => ({
      id: nextItem++,
      batch: id,
      name: f.name,
      size: f.size,
      loaded: 0,
      status: 'queued',
    })),
  ]
  publish()
  return {
    id,
    progress(at, loaded, saving) {
      let before = 0
      for (const k of at) {
        const size = items.filter((i) => i.batch === id)[k]?.size ?? 0
        const mine = Math.min(Math.max(loaded - before, 0), size)
        before += size
        change(id, k, (i) =>
          i.status === 'done' || i.status === 'failed'
            ? i
            : {
                ...i,
                loaded: mine,
                status: saving && mine >= size ? 'saving' : 'uploading',
              },
        )
      }
    },
    done(at) {
      for (const k of at)
        change(id, k, (i) => ({ ...i, loaded: i.size, status: 'done' }))
    },
    stop(at, message) {
      at.forEach((k, n) =>
        change(id, k, (i) =>
          i.status === 'done'
            ? i
            : {
                ...i,
                status: 'failed',
                error: n === 0 ? message : 'Not added',
              },
        ),
      )
    },
    refuse(at, message) {
      change(id, at, (i) => ({
        ...i,
        status: 'failed',
        error: message,
        final: true,
      }))
    },
    detach() {
      const b = batches.get(id)
      if (b) b.retry = undefined
      publish()
    },
    cancelled() {
      items = items.map((i) =>
        i.batch === id && isActive(i)
          ? { ...i, status: 'failed', error: 'Stopped' }
          : i,
      )
      publish()
    },
  }
}

/** Stop everything still going, in every form. */
export function stopAll() {
  const active = new Set(items.filter(isActive).map((i) => i.batch))
  active.forEach((b) => batches.get(b)?.cancel())
}

/** Whether a failed file can be added again (the form that started it is
 * still there). */
export function canRetry(item: UploadItem): boolean {
  return (
    item.status === 'failed' && !item.final && !!batches.get(item.batch)?.retry
  )
}

/** Add the failed files of a batch again, through the form that started them. */
export function retryFailed(batch: number) {
  const b = batches.get(batch)
  if (!b?.retry) return
  const failed = items.filter(
    (i) => i.batch === batch && i.status === 'failed' && canRetry(i),
  )
  if (failed.length === 0) return
  const names = new Set(failed.map((i) => i.id))
  const mineAll = items.filter((i) => i.batch === batch)
  const again = b.files.filter((_, k) => names.has(mineAll[k]?.id))
  items = items.filter((i) => !names.has(i.id))
  publish()
  b.retry(again)
}

/** Clear the finished and failed rows. */
export function clearFinished() {
  items = items.filter(isActive)
  const live = new Set(items.map((i) => i.batch))
  for (const id of [...batches.keys()]) if (!live.has(id)) batches.delete(id)
  publish()
}

export function useUploads(): UploadSnapshot {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb)
      return () => listeners.delete(cb)
    },
    () => snapshot,
  )
}

/** For tests. */
export function resetUploads(now?: () => number) {
  items = []
  batches.clear()
  samples = []
  snapshot = empty
  clock = now ?? (() => performance.now())
  listeners.forEach((l) => l())
}
