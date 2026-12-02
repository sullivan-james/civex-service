import type { StepBuilt } from '../api/workflows'
import { formatElapsed } from '../pages/hostedRuns'

/** A part's time: '' when not said or under 0.05 s, "<1s" under a second. */
export const secs = (s: number | null | undefined) =>
  s == null || s < 0.05 ? '' : s < 1 ? '<1s' : formatElapsed(s * 1000)

/** "prepared in 41 s: image 2 s · setup 37 s · sandbox 2 s", or ''. */
export function preparedText(b: StepBuilt): string {
  const parts = [
    ['image', b.image_seconds],
    ['setup', b.setup_seconds],
    ['sandbox', b.sandbox_seconds],
  ].filter(([, s]) => typeof s === 'number' && s >= 0.05) as [string, number][]
  if (parts.length === 0) return ''
  const total = parts.reduce((a, [, s]) => a + s, 0)
  return `Prepared in ${secs(total)}: ${parts
    .map(([k, s]) => `${k} ${secs(s)}`)
    .join(' · ')}`
}

/** Time on runners from its minutes: "0.9 s" under a minute, else
 * "2.5 min". */
export function runnerTime(minutes: number): string {
  if (minutes < 1) {
    const s = minutes * 60
    return `${s < 10 ? s.toFixed(1) : Math.round(s)} s`
  }
  return `${minutes < 10 ? minutes.toFixed(1) : Math.round(minutes)} min`
}

/** "waited 40s for a runner · prepared in 12s", or '' when neither took a
 * second. */
export function beforeText(st: {
  waited_seconds?: number | null
  prepared_seconds?: number | null
}) {
  const parts = []
  if ((st.waited_seconds ?? 0) >= 1)
    parts.push(
      `waited ${formatElapsed(st.waited_seconds! * 1000)} for a runner`,
    )
  if ((st.prepared_seconds ?? 0) >= 1)
    parts.push(`prepared in ${formatElapsed(st.prepared_seconds! * 1000)}`)
  return parts.join(' · ')
}
