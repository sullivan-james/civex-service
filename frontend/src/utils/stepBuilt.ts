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
