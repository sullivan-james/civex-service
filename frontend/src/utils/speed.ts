/** How fast bytes are moving and how long the rest will take, for what the
 * browser itself sends: the one rule for it, the same as the server's
 * (`civex.domain.rates`). The speed is over the last few seconds, and 0 until
 * it can be told. */

const WINDOW_MS = 15_000
const MIN_SPAN_MS = 500

export interface Speed {
  rate: number
  /** Seconds left; null when it can't be told. */
  eta: number | null
}

export function createSpeed(): (
  at: number,
  done: number,
  total: number,
) => Speed {
  const points: { at: number; done: number }[] = []
  return (at, done, total) => {
    points.push({ at, done })
    // The last point from before the window stays, so a gap counts as time.
    while (points.length > 2 && at - points[1].at >= WINDOW_MS) points.shift()
    const span = at - points[0].at
    const rate =
      span >= MIN_SPAN_MS
        ? (Math.max(0, done - points[0].done) / span) * 1000
        : 0
    const left = Math.max(0, total - done)
    return { rate, eta: rate > 0 && left > 0 ? left / rate : null }
  }
}
