import { useCallback, useContext, useEffect, useRef, useState } from 'react'
import { UploadsBusyContext } from './uploadCollection'
import {
  fileBatches,
  filesApi,
  UploadConnectionError,
  type BatchResult,
  type FileRef,
  type UploadInfo,
} from '../api/files'
import { DirectUnavailable, sendDirect, sendsDirect } from '../api/directUpload'
import { createSpeed } from '../utils/speed'
import { formatSize } from '../utils/storage'
import { offeredNow } from './useFeatures'
import { startUpload, type UploadTracker } from '../uploads/uploadStore'

/** Sends one file and answers its reference: given to `useFileUploads` where
 * each file is its own request (a record's field, saved with the file),
 * instead of the batch upload. A refusal rejects with the reason. */
export type FileSender = (
  file: File,
  onProgress: (info: UploadInfo) => void,
  signal: AbortSignal,
) => Promise<FileRef>

/** Files being added, as it goes: which file is going in, and how far the
 * whole selection has got (bytes, speed, time left), or that every byte is in
 * and civex is saving the last of a batch. */
export interface UploadProgressState {
  /** The file going in now, from 0, of `total`. */
  index: number
  total: number
  name: string
  /** Bytes of the whole selection, and how many are in. */
  size: number
  loaded: number
  /** Bytes per second since the selection started; 0 until there is a reading. */
  rate: number
  /** Seconds left at that rate, or null when it can't be told yet. */
  eta: number | null
  /** Every byte of a batch is in; civex is hashing and writing it. */
  saving: boolean
}

/** A selection that stopped part way: what went wrong, on which file, and the
 * files from that one on, so they can be added again. */
export interface UploadStop {
  name: string
  message: string
  rest: File[]
  /** How many of the selection were added before it stopped. */
  added: number
  total: number
}

export interface UploadOutcome {
  /** The files that went in, in order, even if the selection stopped. */
  refs: FileRef[]
  cancelled: boolean
  /** Set when a file couldn't be added. */
  stopped: UploadStop | null
}

/** Waits before sending a batch again after the connection dropped. Sending
 * one again is safe: files are stored by content, so one that already went
 * in is recognised, not stored twice. */
export const RETRY_DELAYS_MS = [2000]

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms)
    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new DOMException('Upload cancelled', 'AbortError'))
      },
      { once: true },
    )
  })
}

/** Whether a file can no longer be read: it was changed, moved or deleted, or
 * its drive unplugged, after it was chosen. The browser ends the request the
 * same way as when the connection drops, so the file itself is asked. */
async function unreadable(file: File): Promise<boolean> {
  try {
    await file.slice(0, 1).arrayBuffer()
    return false
  } catch (err) {
    return (
      err instanceof DOMException &&
      (err.name === 'NotFoundError' || err.name === 'NotReadableError')
    )
  }
}

/** A selection in requests, in order: big files alone, straight to storage
 * (`direct`, where the server offers it), the rest in batches through civex. */
export function uploadPlan(
  files: File[],
  direct: boolean,
): { files: File[]; direct: boolean }[] {
  const plan: { files: File[]; direct: boolean }[] = []
  let small: File[] = []
  const flush = () => {
    for (const batch of fileBatches(small))
      plan.push({ files: batch, direct: false })
    small = []
  }
  for (const file of files) {
    if (direct && sendsDirect(file)) {
      flush()
      plan.push({ files: [file], direct: true })
    } else small.push(file)
  }
  flush()
  return plan
}

/** Which file of `sizes` the `loaded`-th byte belongs to. */
function fileAt(sizes: number[], loaded: number): number {
  let end = 0
  for (let i = 0; i < sizes.length; i++) {
    end += sizes[i]
    if (loaded < end) return i
  }
  return Math.max(0, sizes.length - 1)
}

/** Adds files to civex a batch at a time (`fileBatches`: a few requests
 * however many files there are), reporting live progress and letting the
 * person stop. Nothing is lost when a selection stops: cancelling keeps what
 * had gone in, and a file that can't be added stops it with `stopped` saying
 * why and holding the rest, so the caller saves what went in and offers the
 * rest again (`UploadStopped`). With a `sender`, files go one request each
 * through it, in order, with the same progress and the same stop on the
 * first that is refused. */
export function useFileUploads(collectionId?: string, sender?: FileSender) {
  const [current, setCurrent] = useState<UploadProgressState | null>(null)
  const [stopped, setStopped] = useState<UploadStop | null>(null)
  const [running, setRunning] = useState(false)
  const controller = useRef<AbortController | null>(null)
  const busy = useContext(UploadsBusyContext)
  const trackers = useRef(new Set<UploadTracker>())
  useEffect(() => {
    const mine = trackers.current
    return () => {
      mine.forEach((t) => t.detach())
      mine.clear()
    }
  }, [])
  useEffect(() => {
    if (!running || !busy) return
    busy(1)
    return () => busy(-1)
  }, [running, busy])

  /** One big file straight to storage; through civex after all when
   * storage can't be reached from this page. */
  const sendStraight = useCallback(
    async (
      file: File,
      report: (info: UploadInfo) => void,
      signal: AbortSignal,
    ): Promise<BatchResult> => {
      try {
        return {
          files: [await sendDirect(file, report, signal)],
          stopped: null,
        }
      } catch (err) {
        // civex could not be reached to start or finish it (`fetch` says so
        // with a `TypeError`, in the browser's words): a dropped connection.
        if (err instanceof TypeError)
          throw new UploadConnectionError('The connection dropped')
        if (!(err instanceof DirectUnavailable)) throw err
        return filesApi.uploadBatch([file], report, collectionId, signal)
      }
    },
    [collectionId],
  )

  const run = useCallback(
    async (
      all: File[],
      /** Adds files again: what the panel's "Try again" calls (the form's
       * own way of adding, so what goes in is saved where the form wants). */
      retry?: (files: File[]) => void,
    ): Promise<UploadOutcome> => {
      const abort = new AbortController()
      controller.current = abort
      setRunning(true)
      setStopped(null)
      const refs: FileRef[] = []
      const tracker = startUpload(all, () => abort.abort(), retry)
      trackers.current.add(tracker)
      // Files that will not fit in the room the host has left are refused now,
      // not after they have all gone up.
      let room: number | null
      try {
        room = await filesApi.room()
      } catch {
        room = null // (no answer is no limit: the host refuses what is too big)
      }
      const files: File[] = []
      const origin: number[] = []
      let left = room
      all.forEach((f, k) => {
        if (left != null && f.size > left) {
          tracker.refuse(
            k,
            `Does not fit: ${formatSize(Math.max(left, 0))} of room left`,
          )
          return
        }
        if (left != null) left -= f.size
        files.push(f)
        origin.push(k)
      })
      const size = files.reduce((n, f) => n + f.size, 0)
      const speed = createSpeed()
      speed(performance.now(), 0, size)
      let before = 0 // bytes of the batches already in

      function say(
        first: number,
        batch: File[],
        loaded: number,
        saving: boolean,
      ) {
        const done = before + loaded
        const i =
          first +
          fileAt(
            batch.map((f) => f.size),
            loaded,
          )
        tracker.progress(
          batch.map((_, k) => origin[first + k]),
          loaded,
          saving,
        )
        setCurrent({
          index: i,
          total: files.length,
          name: files[i].name,
          size,
          loaded: done,
          ...speed(performance.now(), done, size),
          saving,
        })
      }

      function stop(index: number, message: string): UploadOutcome {
        const stop: UploadStop = {
          name: files[index].name,
          message,
          rest: files.slice(index),
          added: refs.length,
          total: files.length,
        }
        tracker.stop(origin.slice(index), message)
        setStopped(stop)
        return { refs, cancelled: false, stopped: stop }
      }

      try {
        const plan = sender
          ? files.map((f) => ({ files: [f], direct: false }))
          : uploadPlan(files, offeredNow('direct_files'))
        for (const { files: batch, direct: straight } of plan) {
          const first = refs.length
          say(first, batch, 0, false)
          let result
          for (let attempt = 0; ; attempt++) {
            try {
              const report = (info: UploadInfo) =>
                say(first, batch, info.loaded, info.saving)
              result = sender
                ? { files: [await sender(batch[0], report, abort.signal)] }
                : straight
                  ? await sendStraight(batch[0], report, abort.signal)
                  : await filesApi.uploadBatch(
                      batch,
                      report,
                      collectionId,
                      abort.signal,
                    )
              break
            } catch (err) {
              if (err instanceof DOMException && err.name === 'AbortError')
                throw err
              if (err instanceof UploadConnectionError) {
                // Not the connection after all: sending it again, now or
                // from "Try again", would end the same way.
                let gone = -1
                for (let k = 0; k < batch.length && gone < 0; k++)
                  if (await unreadable(batch[k])) gone = k
                if (gone >= 0) {
                  const outcome = stop(
                    first,
                    `${batch[gone].name} changed or was moved after it was chosen`,
                  )
                  tracker.refuse(
                    origin[first + gone],
                    'Changed or moved after it was chosen. Choose it again.',
                  )
                  return outcome
                }
              }
              const again =
                err instanceof UploadConnectionError &&
                attempt < RETRY_DELAYS_MS.length
              if (!again)
                return stop(
                  first,
                  err instanceof Error ? err.message : String(err),
                )
              await wait(RETRY_DELAYS_MS[attempt], abort.signal)
            }
          }
          refs.push(...result.files)
          tracker.done(result.files.map((_, k) => origin[first + k]))
          if ('stopped' in result && result.stopped)
            return stop(first + result.stopped.index, result.stopped.message)
          before += batch.reduce((n, f) => n + f.size, 0)
        }
        return { refs, cancelled: false, stopped: null }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          tracker.cancelled()
          return { refs, cancelled: true, stopped: null }
        }
        tracker.stop(origin.slice(refs.length), 'Not added')
        throw err
      } finally {
        controller.current = null
        setCurrent(null)
        setRunning(false)
      }
    },
    [collectionId, sender, sendStraight],
  )

  const cancel = useCallback(() => controller.current?.abort(), [])
  const dismiss = useCallback(() => setStopped(null), [])

  return { current, uploading: running, run, cancel, stopped, dismiss }
}
