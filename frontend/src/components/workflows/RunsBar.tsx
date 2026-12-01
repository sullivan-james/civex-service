import { useState } from 'react'
import { Link } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { runsApi, type RunRow } from '../../api/workflows'
import { useHasFeature } from '../../hooks/useFeatures'
import { Button, IconButton } from '../ui'
import { X } from '../ui/icons'

const LIVE = ['pending', 'running']
const isLive = (r: RunRow) => LIVE.includes(r.status)
/** How long a run that worked stays on the bar after it ends. */
const DONE_SHOWN_MS = 6000
const POLL_MS = 3000
const MOST_LINES = 3

const KEY = 'civex.runs.bar'

interface Kept {
  /** Runs this tab started or has seen running. */
  seen: string[]
  /** Failed or stopped runs the person has closed. */
  dismissed: string[]
}

function kept(): Kept {
  try {
    const v = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as Kept | null
    return { seen: v?.seen ?? [], dismissed: v?.dismissed ?? [] }
  } catch {
    return { seen: [], dismissed: [] }
  }
}

function keep(next: Kept) {
  try {
    sessionStorage.setItem(
      KEY,
      JSON.stringify({
        seen: next.seen.slice(-200),
        dismissed: next.dismissed.slice(-200),
      }),
    )
  } catch {
    // The bar still works for this page.
  }
}

/** Tell the bar about runs just started here, so it shows them at once. */
export function noteRunsStarted(ids: string[]) {
  const k = kept()
  keep({ ...k, seen: [...k.seen, ...ids.filter((i) => !k.seen.includes(i))] })
}

/** A run's state in plain words. */
export function runStateText(r: RunRow): string {
  if (r.status === 'completed') return 'Done'
  if (r.status === 'failed') return 'Failed'
  if (r.status === 'cancelled') return 'Stopped'
  switch (r.stage ?? (r.status === 'running' ? 'running' : 'queued')) {
    case 'waiting_for_runner':
      return 'Waiting for a runner'
    case 'preparing':
      return 'Preparing'
    case 'running':
      return 'Running'
    default:
      return 'Queued'
  }
}

/** "37 of 120 records", "chunk 2 of 5", and how many failed. */
export function runProgressText(r: RunRow): string {
  const parts: string[] = []
  if (r.chunks_total && r.chunks_total > 1) {
    const at = isLive(r)
      ? Math.min((r.chunks_done ?? 0) + 1, r.chunks_total)
      : (r.chunks_done ?? r.chunks_total)
    parts.push(`chunk ${at} of ${r.chunks_total}`)
  } else if (r.total && r.total > 1) {
    parts.push(
      `${(r.done ?? 0).toLocaleString()} of ${r.total.toLocaleString()} records`,
    )
  }
  if (r.failed) parts.push(`${r.failed.toLocaleString()} failed`)
  return parts.join(' · ')
}

/** What several runs come to in a few words: "2 running · 1 waiting". */
function summary(runs: RunRow[]): string {
  const n = (f: (r: RunRow) => boolean) => runs.filter(f).length
  const running = n(
    (r) => isLive(r) && ['Running', 'Preparing'].includes(runStateText(r)),
  )
  const waiting = n((r) => isLive(r)) - running
  const failed = n((r) => r.status === 'failed')
  const stopped = n((r) => r.status === 'cancelled')
  const done = n((r) => r.status === 'completed')
  return [
    running && `${running} running`,
    waiting && `${waiting} waiting`,
    failed && `${failed} failed`,
    stopped && `${stopped} stopped`,
    done && `${done} done`,
  ]
    .filter(Boolean)
    .join(' · ')
}

/** When each run this tab has watched was first seen ended. */
const endedAt = new Map<string, number>()
let wasLive = new Set<string>()

interface Listed {
  runs: RunRow[]
  /** When this was read. */
  now: number
  ended: Record<string, number>
}

const isMine = (r: RunRow, seen: string[]) =>
  r.mine === true || (r.mine !== false && seen.includes(r.id))

/** A slim bar above the records: the runs you started and how each stands.
 * It asks again every few seconds only while one is going, and when a run ends
 * the records on screen are read again. */
export function RunsBar() {
  const qc = useQueryClient()
  const [mem, setMem] = useState<Kept>(kept)
  const [open, setOpen] = useState(false)
  const has = useHasFeature()
  const { data } = useQuery({
    queryKey: ['hosted-runs', 'bar'],
    enabled: has('workflows'),
    queryFn: async (): Promise<Listed> => {
      const got = await runsApi.list()
      const runs = Array.isArray(got) ? got : []
      const now = Date.now()
      // Runs of yours that are going are remembered, so their end is shown.
      const live = runs.filter((r) => isLive(r) && isMine(r, kept().seen))
      noteRunsStarted(live.map((r) => r.id))
      const liveIds = new Set(live.map((r) => r.id))
      // A run that was going and no longer is has ended: what it changed is
      // read again.
      if ([...wasLive].some((id) => !liveIds.has(id))) {
        void qc.invalidateQueries({ queryKey: ['records'] })
        void qc.invalidateQueries({ queryKey: ['record'] })
        void qc.invalidateQueries({ queryKey: ['record-counts'] })
      }
      wasLive = liveIds
      const seen = kept().seen
      for (const r of runs)
        if (!isLive(r) && seen.includes(r.id) && !endedAt.has(r.id))
          endedAt.set(r.id, now)
      return { runs, now, ended: Object.fromEntries(endedAt) }
    },
    refetchInterval: (q) => {
      const d = q.state.data
      if (!d) return false
      const seen = kept().seen
      const going = d.runs.some((r) => isLive(r) && isMine(r, seen))
      // A run that worked stays a moment, then the next read drops it.
      const fading = d.runs.some(
        (r) =>
          r.status === 'completed' &&
          d.ended[r.id] !== undefined &&
          d.now - d.ended[r.id] < DONE_SHOWN_MS,
      )
      return going || fading ? POLL_MS : false
    },
  })
  const stop = useMutation({
    mutationFn: (id: string) => runsApi.cancel(id),
    onSettled: () => qc.invalidateQueries({ queryKey: ['hosted-runs'] }),
  })
  if (!data) return null
  // (read again each time: a run started from the menu is added outside)
  const seenNow = [...kept().seen, ...Object.keys(data.ended)]
  const shown = data.runs.filter((r) => {
    if (isLive(r)) return isMine(r, seenNow)
    if (data.ended[r.id] === undefined || mem.dismissed.includes(r.id))
      return false
    if (r.status !== 'completed') return true
    return data.now - data.ended[r.id] < DONE_SHOWN_MS
  })
  if (shown.length === 0) return null

  const dismiss = (ids: string[]) => {
    const next = { ...kept(), dismissed: [...kept().dismissed, ...ids] }
    keep(next)
    setMem(next)
  }
  const many = shown.length > MOST_LINES
  const lines = many && !open ? [] : shown
  return (
    <div
      role="status"
      aria-label="Runs"
      className="mb-3 rounded-md border border-border bg-canvas-subtle px-3 py-1.5 text-sm"
    >
      {many && (
        <div className="flex items-center gap-2">
          <span className="min-w-0 flex-1 truncate">{summary(shown)}</span>
          <Button size="sm" variant="ghost" onClick={() => setOpen((o) => !o)}>
            {open ? 'Hide' : 'Show'}
          </Button>
        </div>
      )}
      {lines.map((r) => {
        const progress = runProgressText(r)
        return (
          <div
            key={r.id}
            className={`flex items-center gap-2 py-0.5 transition-opacity ${r.status === 'completed' ? 'opacity-70' : ''}`}
          >
            <Link
              to={`/runs/${encodeURIComponent(r.id)}`}
              className="min-w-0 flex-1 truncate hover:underline"
            >
              <span className="font-medium">{r.workflow}</span>
              <span
                className={
                  r.status === 'failed' ? ' text-danger' : ' text-fg-muted'
                }
              >
                {' · '}
                {runStateText(r)}
                {progress && ` · ${progress}`}
              </span>
            </Link>
            {isLive(r) ? (
              <Button
                size="sm"
                disabled={stop.isPending}
                onClick={() => stop.mutate(r.id)}
              >
                Stop
              </Button>
            ) : (
              r.status !== 'completed' && (
                <IconButton
                  icon={X}
                  aria-label={`Dismiss ${r.workflow}`}
                  onClick={() => dismiss([r.id])}
                />
              )
            )}
          </div>
        )
      })}
    </div>
  )
}
