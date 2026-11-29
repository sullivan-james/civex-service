import { useEffect, useMemo, useState } from 'react'
import { fileAccessApi, type FileProgress } from '../api/fileAccess'
import { newProgressId } from '../components/files/fileFlows'

/** An id to tag one request with, new whenever `key` changes, so a bar never
 * shows the last run's numbers. */
export function useProgressId(key: unknown = null): string {
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => newProgressId(), [key])
}

/** How far the request tagged with `id` has got, asked every so often while
 * `active` (null until the server has begun, and again once it is done). For
 * work that is only worked out (what a delete would take, what a restore would
 * bring back) or that is one request (a restore of everything). */
export function useProgressWatch(
  id: string,
  active: boolean,
  every = 400,
): FileProgress | null {
  const [seen, setSeen] = useState<{ id: string; p: FileProgress } | null>(null)
  useEffect(() => {
    if (!active) return
    let stopped = false
    const ask = async () => {
      try {
        const p = await fileAccessApi.progress(id)
        if (!stopped) setSeen({ id, p })
      } catch {
        /* not begun yet, or already forgotten */
      }
    }
    void ask()
    const timer = setInterval(() => void ask(), every)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [active, id, every])
  // Only what was heard for this id, and only while it is being asked.
  return active && seen?.id === id ? seen.p : null
}
