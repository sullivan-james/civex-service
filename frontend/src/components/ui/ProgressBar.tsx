import { barPercent, type ProgressStage } from '../../utils/backgroundTasks'

/** How far along something is, or how full, as a bar: `fraction` 0 to 1. The
 * one bar in the app (the status bar, moves, uploads, a drive's space), so the
 * same kind of thing looks the same wherever it is shown. `meter` is for how
 * full something is rather than how far a task has got; `warn` colours it as
 * worth a look; `busy` pulses it while the end can't be measured.
 *
 * With `stages` it is one action's bar from start to end: a tick marks where
 * each stage ends, and `waiting` (the current stage can't count yet) shimmers
 * that stage's stretch only, never the whole bar. */
export function ProgressBar({
  fraction,
  label,
  className = 'w-40 sm:w-64',
  meter = false,
  warn = false,
  busy = false,
  thin = false,
  muted = false,
  stages,
  waiting = false,
}: {
  fraction: number
  /** What it measures, for a screen reader. */
  label: string
  className?: string
  meter?: boolean
  warn?: boolean
  busy?: boolean
  thin?: boolean
  /** A share that is not the main thing (kept only for history, say). */
  muted?: boolean
  stages?: ProgressStage[]
  waiting?: boolean
}) {
  const pct = barPercent(fraction)
  if (stages && stages.length > 0) {
    const current = stages.find((s) => s.state === 'current')
    return (
      <div
        role="progressbar"
        aria-label={label}
        aria-valuenow={pct}
        aria-valuetext={current ? `${current.label}, ${pct}%` : `${pct}%`}
        aria-valuemin={0}
        aria-valuemax={100}
        className={`relative ${thin ? 'h-1.5' : 'h-2'} overflow-hidden rounded-full bg-canvas-inset ${className}`}
      >
        <div
          data-part="fill"
          className="h-full bg-accent transition-[width]"
          style={{ width: `${pct}%` }}
        />
        {waiting && current && (
          <div
            data-part="waiting"
            className="absolute inset-y-0 animate-pulse bg-accent/40"
            style={{
              left: `${barPercent(Math.max(fraction, current.start))}%`,
              width: `${Math.max(0, barPercent(current.end) - barPercent(Math.max(fraction, current.start)))}%`,
            }}
          />
        )}
        {stages.slice(0, -1).map((s) => (
          <div
            key={s.label}
            data-part="checkpoint"
            title={s.label}
            className="absolute inset-y-0 w-px bg-canvas"
            style={{ left: `${barPercent(s.end)}%` }}
          />
        ))}
      </div>
    )
  }
  return (
    <div
      role={meter ? 'meter' : 'progressbar'}
      aria-label={label}
      aria-valuenow={busy ? undefined : pct}
      aria-valuemin={0}
      aria-valuemax={100}
      className={`${thin ? 'h-1.5' : 'h-2'} overflow-hidden rounded-full bg-canvas-inset ${className}`}
    >
      <div
        className={`h-full transition-[width] ${warn ? 'bg-attention' : muted ? 'bg-fg-subtle' : 'bg-accent'} ${busy ? 'animate-pulse' : ''}`}
        style={{ width: `${busy ? 100 : pct}%` }}
      />
    </div>
  )
}
