import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { runsApi, type RunRow } from '../../api/workflows'
import { useHasFeature } from '../../hooks/useFeatures'
import { errorMessage } from '../../lib/errors'
import { Button, IconButton } from '../ui'
import { AlertTriangle, Check, Loader2, X, XCircle } from '../ui/icons'
import { livePoll } from '../../hooks/useLiveUpdates'

const LIVE = ['pending', 'running']
const isLive = (r: RunRow) => LIVE.includes(r.status)
/** Done, but something was left out or came with a warning. */
const warned = (r: RunRow) =>
  r.status === 'completed' &&
  ((r.not_allowed_count ?? 0) > 0 || (r.warning_count ?? 0) > 0)
/** How long a run stays on the bar after it ends: one that worked briefly,
 * one that failed or was stopped long enough to be noticed. Its page keeps it. */
const DONE_SHOWN_MS = 12000
const ENDED_SHOWN_MS = 60000
const shownFor = (r: RunRow) =>
  r.status === 'completed' ? DONE_SHOWN_MS : ENDED_SHOWN_MS
const POLL_MS = 3000
const MOST_LINES = 3

const KEY = 'civex.runs.bar'

interface Kept {
  /** Runs this tab started or has seen running. */
  seen: string[]
  /** Runs the person has closed (one still going stays closed when it ends). */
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
  if (r.status === 'completed')
    return r.not_allowed_count
      ? `Done · ${r.not_allowed_count.toLocaleString()} not saved`
      : r.warning_count
        ? `Done · ${r.warning_count.toLocaleString()} ${r.warning_count === 1 ? 'warning' : 'warnings'}`
        : 'Done'
  if (r.status === 'failed') return 'Failed'
  if (r.status === 'cancelled') return 'Stopped'
  switch (r.stage ?? (r.status === 'running' ? 'running' : 'queued')) {
    case 'waiting_for_runner':
      return 'Waiting for a runner'
    case 'gathering':
      return 'Preparing'
    case 'preparing':
      return 'Setting up'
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
    (r) =>
      isLive(r) &&
      ['Running', 'Preparing', 'Setting up'].includes(runStateText(r)),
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

/** A bar above the records, coloured by how they stand: the runs you started and how each stands.
 * It asks again every few seconds only while one is going, and when a run ends
 * the records on screen are read again. */
export function RunsBar() {
  const qc = useQueryClient()
  const [mem, setMem] = useState<Kept>(kept)
  const [open, setOpen] = useState(false)
  const [heldAll, setHeldAll] = useState(false)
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
      for (const r of runs) {
        if (isLive(r) || endedAt.has(r.id)) continue
        if (seen.includes(r.id)) endedAt.set(r.id, now)
        // One of yours that ended just before this page opened (it was
        // started somewhere else and was quick) is shown for what is left
        // of its time.
        else if (r.mine === true && r.finished_at) {
          const at = Date.parse(r.finished_at)
          if (now - at < shownFor(r)) endedAt.set(r.id, at)
        }
      }
      return { runs, now, ended: Object.fromEntries(endedAt) }
    },
    refetchInterval: (q) => {
      const d = q.state.data
      if (!d) return false
      const seen = kept().seen
      const going = d.runs.some((r) => isLive(r) && isMine(r, seen))
      // An ended run stays a while, then the next read drops it.
      const fading = d.runs.some(
        (r) =>
          !isLive(r) &&
          d.ended[r.id] !== undefined &&
          d.now - d.ended[r.id] < shownFor(r),
      )
      return going || fading ? livePoll(POLL_MS) : false
    },
  })
  const decide = useMutation({
    // One at a time: each is checked and applied on its own.
    mutationFn: async ({
      ids,
      approve,
    }: {
      ids: string[]
      approve: boolean
    }) => {
      for (const id of ids)
        await (approve ? runsApi.approve(id) : runsApi.reject(id))
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['hosted-runs'] })
      void qc.invalidateQueries({ queryKey: ['records'] })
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
    if (mem.dismissed.includes(r.id)) return false
    if (isLive(r)) return isMine(r, seenNow)
    if (data.ended[r.id] === undefined) return false
    return data.now - data.ended[r.id] < shownFor(r)
  })
  const held = data.runs.filter(
    (r) =>
      r.status === 'review' && r.mine === true && !mem.dismissed.includes(r.id),
  )
  if (shown.length === 0 && held.length === 0) return null

  const dismiss = (ids: string[]) => {
    const next = { ...kept(), dismissed: [...kept().dismissed, ...ids] }
    keep(next)
    setMem(next)
  }
  const many = shown.length > MOST_LINES
  const lines = many && !open ? [] : shown
  // The bar takes a colour only when every run in it agrees; a mix stays
  // plain and each run says how it went (a failed one in red).
  const tone = shown.every((r) => r.status === 'failed')
    ? 'border-danger-muted bg-danger-subtle'
    : shown.every(isLive)
      ? 'border-accent-muted bg-accent-subtle'
      : shown.every((r) => r.status === 'completed' && !warned(r))
        ? 'border-success-muted bg-success-subtle'
        : 'border-border bg-canvas-subtle'
  // What waits for you, one row per workflow however many runs hold changes,
  // at most three rows; the rest are one "Show all" away.
  const heldGroups = [...new Set(held.map((r) => r.workflow))].map((w) => {
    const runs = held.filter((r) => r.workflow === w)
    return {
      workflow: w,
      runs,
      changes: runs.reduce((n, r) => n + (r.held_count ?? 0), 0),
    }
  })
  const heldRows = heldAll ? heldGroups : heldGroups.slice(0, 3)
  const heldBar = held.length > 0 && (
    <div
      role="region"
      aria-label="Changes waiting for you"
      className="w-full rounded-lg border border-attention-muted bg-attention-subtle px-3 py-2 text-sm"
    >
      {heldRows.map((g) => (
        <div
          key={g.workflow}
          className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1"
        >
          <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
            <span className="font-medium">{g.workflow}</span>
            <span className="text-fg-muted">
              {' · '}
              {g.changes > 0
                ? `${g.changes.toLocaleString()} change${g.changes === 1 ? '' : 's'} wait for your approval`
                : 'changes wait for your approval'}
              {g.runs.length > 1 && ` (${g.runs.length} runs)`}
            </span>
          </span>
          <div className="flex shrink-0 items-center gap-1">
            <Button
              size="sm"
              variant="default"
              disabled={decide.isPending}
              onClick={() =>
                decide.mutate({ ids: g.runs.map((r) => r.id), approve: true })
              }
            >
              {g.runs.length > 1 ? 'Approve all' : 'Approve'}
            </Button>
            <Button
              size="sm"
              disabled={decide.isPending}
              onClick={() =>
                decide.mutate({ ids: g.runs.map((r) => r.id), approve: false })
              }
            >
              {g.runs.length > 1 ? 'Reject all' : 'Reject'}
            </Button>
            <Button
              size="sm"
              variant="link"
              to={`/runs/${encodeURIComponent(g.runs[0].id)}`}
              aria-label={`Review ${g.workflow}`}
            >
              Review
            </Button>
          </div>
        </div>
      ))}
      {heldGroups.length > 3 && (
        <Button size="sm" variant="link" onClick={() => setHeldAll((o) => !o)}>
          {heldAll ? 'Show fewer' : `Show all (${heldGroups.length - 3} more)`}
        </Button>
      )}
      {decide.error && (
        <p role="alert" className="text-sm text-danger">
          {errorMessage(decide.error)}
        </p>
      )}
    </div>
  )
  return (
    <>
      {heldBar}
      {shown.length > 0 && (
        <div
          role="status"
          aria-label="Runs"
          className={`w-full rounded-lg border px-3 py-2 text-sm ${tone}`}
        >
          {many && (
            <div className="flex flex-wrap items-center gap-2">
              {shown.some(isLive) && (
                <Loader2
                  size={16}
                  className="shrink-0 animate-spin text-accent"
                />
              )}
              <span className="min-w-0 flex-1 font-medium">
                {summary(shown)}
              </span>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setOpen((o) => !o)}
              >
                {open ? 'Hide' : 'Show'}
              </Button>
              <IconButton
                icon={X}
                aria-label="Close all"
                onClick={() => dismiss(shown.map((r) => r.id))}
              />
            </div>
          )}
          {lines.map((r) => {
            const progress = runProgressText(r)
            const share =
              isLive(r) && r.total && r.total > 1
                ? Math.min(1, (r.done ?? 0) / r.total)
                : null
            return (
              <div
                key={r.id}
                className={`flex flex-wrap items-center gap-x-3 gap-y-1 py-1 ${many ? 'border-t border-border first:border-t-0' : ''} ${r.status === 'failed' && !shown.every((x) => x.status === 'failed') ? 'rounded bg-danger-subtle px-2' : ''}`}
              >
                {isLive(r) ? (
                  <Loader2
                    size={16}
                    className="shrink-0 animate-spin text-accent"
                  />
                ) : r.status === 'completed' ? (
                  <Check size={16} className="shrink-0 text-success" />
                ) : r.status === 'failed' ? (
                  <XCircle size={16} className="shrink-0 text-danger" />
                ) : null}
                <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                  <span className="font-medium">{r.workflow}</span>
                  <span
                    className={
                      r.status === 'failed' ? 'text-danger' : 'text-fg-muted'
                    }
                  >
                    {' · '}
                    {runStateText(r)}
                    {progress && ` · ${progress}`}
                  </span>
                </span>
                {share !== null && (
                  <span
                    role="progressbar"
                    aria-label={`${r.workflow} progress`}
                    aria-valuemin={0}
                    aria-valuemax={r.total ?? 0}
                    aria-valuenow={r.done ?? 0}
                    className="h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-canvas-inset"
                  >
                    <span
                      className="block h-full rounded-full bg-accent transition-[width]"
                      style={{ width: `${Math.round(share * 100)}%` }}
                    />
                  </span>
                )}
                <div className="flex shrink-0 items-center gap-1">
                  <Button
                    size="sm"
                    variant="link"
                    to={`/runs/${encodeURIComponent(r.id)}`}
                    aria-label={`View ${r.workflow}`}
                  >
                    View
                  </Button>
                  {isLive(r) && (
                    <Button
                      size="sm"
                      disabled={stop.isPending}
                      onClick={() => stop.mutate(r.id)}
                    >
                      Stop
                    </Button>
                  )}
                  <IconButton
                    icon={X}
                    aria-label={`Close ${r.workflow}`}
                    onClick={() => dismiss([r.id])}
                  />
                </div>
              </div>
            )
          })}
        </div>
      )}
    </>
  )
}
