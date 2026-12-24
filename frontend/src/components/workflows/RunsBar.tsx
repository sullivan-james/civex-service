import { counted } from '../../lib/utils'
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
    case 'no_runner':
      return 'No runner is online'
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
  if (r.stage === 'gathering' && r.preparing_total)
    return `${(r.preparing_done ?? 0).toLocaleString()} of ${r.preparing_total.toLocaleString()} records read`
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
  // What waits for you, one row per workflow however many of its runs hold
  // changes.
  const heldGroups = [...new Set(held.map((r) => r.workflow))].map((w) => {
    const runs = held.filter((r) => r.workflow === w)
    return {
      workflow: w,
      runs,
      changes: runs.reduce((n, r) => n + (r.held_count ?? 0), 0),
    }
  })
  const count = (f: (r: RunRow) => boolean) => shown.filter(f).length
  const counts = [
    {
      n: count(isLive),
      text: 'running',
      tone: 'bg-accent-subtle text-accent',
    },
    {
      n: heldGroups.reduce((n, g) => n + g.runs.length, 0),
      text: 'for you',
      tone: 'bg-attention-subtle text-attention',
    },
    {
      n: count((r) => r.status === 'failed'),
      text: 'failed',
      tone: 'bg-danger-subtle text-danger',
    },
    {
      n: count((r) => r.status === 'completed'),
      text: 'done',
      tone: 'bg-success-subtle text-success',
    },
  ].filter((c) => c.n > 0)
  // At most three rows; the rest are one "Show all" away.
  const rows = [
    ...heldGroups.map((g) => ({
      key: `held:${g.workflow}`,
      held: g as (typeof heldGroups)[number] | null,
      run: null as RunRow | null,
    })),
    ...shown.map((r) => ({
      key: r.id,
      held: null as (typeof heldGroups)[number] | null,
      run: r as RunRow | null,
    })),
  ]
  const visible = open ? rows : rows.slice(0, 3)
  const hidden = rows.length - visible.length
  const anyLive = shown.some(isLive)

  return (
    <div
      role="status"
      aria-label="Activity"
      className="w-full rounded-lg border border-border bg-canvas text-sm"
    >
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        <span className="font-semibold">Activity</span>
        {anyLive && <Loader2 size={14} className="animate-spin text-accent" />}
        {counts.map((c) => (
          <span
            key={c.text}
            className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${c.tone}`}
          >
            {c.n.toLocaleString()} {c.text}
          </span>
        ))}
        <span className="flex-1" />
        <Button
          size="sm"
          variant="ghost"
          onClick={() => dismiss(shown.map((r) => r.id))}
        >
          Hide
        </Button>
      </div>
      {visible.map((row) => {
        const held = row.held
        return held ? (
          <div
            key={row.key}
            className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border-muted px-3 py-2"
          >
            <span
              aria-hidden
              className="h-2 w-2 shrink-0 rounded-full bg-attention"
            />
            <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
              <span className="font-medium">{held.workflow}</span>
              <span className="text-fg-muted">
                {' · '}
                {held.changes > 0
                  ? `${counted(held.changes, 'change')} wait for your approval`
                  : 'changes wait for your approval'}
                {held.runs.length > 1 && ` (${held.runs.length} runs)`}
              </span>
            </span>
            <div className="flex shrink-0 items-center gap-1">
              <Button
                size="sm"
                variant="default"
                disabled={decide.isPending}
                onClick={() =>
                  decide.mutate({
                    ids: held.runs.map((r) => r.id),
                    approve: true,
                  })
                }
              >
                {held.runs.length > 1 ? 'Approve all' : 'Approve'}
              </Button>
              <Button
                size="sm"
                disabled={decide.isPending}
                onClick={() =>
                  decide.mutate({
                    ids: held.runs.map((r) => r.id),
                    approve: false,
                  })
                }
              >
                {held.runs.length > 1 ? 'Reject all' : 'Reject'}
              </Button>
              <Button
                size="sm"
                variant="link"
                to={`/runs/${encodeURIComponent(held.runs[0].id)}`}
                aria-label={`Review ${held.workflow}`}
              >
                Review
              </Button>
            </div>
          </div>
        ) : row.run ? (
          <RunLine
            key={row.key}
            r={row.run}
            stopping={stop.isPending}
            onStop={(id) => stop.mutate(id)}
            onClose={(id) => dismiss([id])}
          />
        ) : null
      })}
      {(hidden > 0 || (open && rows.length > 3)) && (
        <div className="border-t border-border-muted px-3 py-1.5">
          <Button size="sm" variant="link" onClick={() => setOpen((o) => !o)}>
            {open ? 'Show fewer' : `Show all (${hidden} more)`}
          </Button>
        </div>
      )}
      {decide.error && (
        <p role="alert" className="px-3 pb-2 text-sm text-danger">
          {errorMessage(decide.error)}
        </p>
      )}
    </div>
  )
}

/** One run on the Activity card: where it stands, its progress, View, Stop. */
function RunLine({
  r,
  stopping,
  onStop,
  onClose,
}: {
  r: RunRow
  stopping: boolean
  onStop: (id: string) => void
  onClose: (id: string) => void
}) {
  const progress = runProgressText(r)
  const share =
    isLive(r) && r.total && r.total > 1
      ? Math.min(1, (r.done ?? 0) / r.total)
      : null
  return (
    <div
      className={`flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border-muted px-3 py-2 ${
        r.status === 'failed' ? 'bg-danger-subtle' : ''
      }`}
    >
      {isLive(r) ? (
        <Loader2 size={16} className="shrink-0 animate-spin text-accent" />
      ) : warned(r) ? (
        <AlertTriangle size={16} className="shrink-0 text-attention" />
      ) : r.status === 'completed' ? (
        <Check size={16} className="shrink-0 text-success" />
      ) : r.status === 'failed' ? (
        <XCircle size={16} className="shrink-0 text-danger" />
      ) : null}
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <span className="font-medium">{r.workflow}</span>
        <span
          className={r.status === 'failed' ? 'text-danger' : 'text-fg-muted'}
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
          <Button size="sm" disabled={stopping} onClick={() => onStop(r.id)}>
            Stop
          </Button>
        )}
        <IconButton
          icon={X}
          aria-label={`Close ${r.workflow}`}
          onClick={() => onClose(r.id)}
        />
      </div>
    </div>
  )
}
