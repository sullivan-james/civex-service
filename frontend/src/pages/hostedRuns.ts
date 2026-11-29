import { useEffect, useState } from 'react'
import type { RunRow } from '../api/workflows'

export const ACTIVE = new Set(['pending', 'running'])
export const isActive = (r: Pick<RunRow, 'status'>) => ACTIVE.has(r.status)

/** Poll fast while something is going, slowly otherwise. */
export const FAST_MS = 3000
export const SLOW_MS = 20000

/** The current time, ticking each second while `on`. */
export function useNow(on: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!on) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [on])
  return now
}

/** "42s", "3m 05s", "1h 02m". */
export function formatElapsed(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, '0')}s`
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`
}

export function elapsedMs(run: RunRow, now: number): number {
  return now - new Date(run.started_at ?? run.created_at).getTime()
}

/** Records done out of total, as 0 to 1, when the host says how many. */
export function fraction(run: RunRow): number | null {
  if (run.total == null || run.total <= 0 || run.done == null) return null
  return Math.min(1, run.done / run.total)
}

/** "1 record, 0 changed": what a run was on, and what it created or updated. */
export function countsText(counts: Record<string, number> | undefined): string {
  if (!counts) return ''
  const plural = (n: number, word: string) =>
    `${n} ${word}${n === 1 ? '' : 's'}`
  const parts: string[] = []
  if (counts.records !== undefined) parts.push(plural(counts.records, 'record'))
  if (counts.changed !== undefined) parts.push(`${counts.changed} changed`)
  if (
    counts.records === undefined &&
    counts.changed === undefined &&
    counts.runs !== undefined
  )
    parts.push(plural(counts.runs, 'run'))
  return parts.join(', ')
}

/** Where the host shows the run, unless that is this app's own page for it
 * (a host that serves civex's pages gives their address): then there is nothing
 * more to view. */
export function viewRunUrl(run: Pick<RunRow, 'id' | 'url'>): string | null {
  if (!run.url) return null
  try {
    const target = new URL(run.url, window.location.href)
    if (
      target.origin === window.location.origin &&
      target.pathname.replace(/\/$/, '').endsWith(`/runs/${run.id}`)
    )
      return null
  } catch {
    // an address that does not parse is shown as given
  }
  return run.url
}
