import type { StepBuilt } from '../api/workflows'
import { formatElapsed } from '../pages/hostedRuns'

/** A part's time: '' when not said or under 0.05 s, "<1s" under a second. */
export const secs = (s: number | null | undefined) =>
  s == null || s < 0.05 ? '' : s < 1 ? '<1s' : formatElapsed(s * 1000)

/** A short measured time: one decimal under 10 s ("1.8 s"), else as
 * elapsed time ("2m 5s"). */
export function shortSecs(s: number): string {
  if (s < 10) return `${s.toFixed(1)} s`
  return formatElapsed(s * 1000)
}

const core = (n: number) => (n <= 1 ? 'core' : 'cores')
const cores = (n: number) => `${n.toLocaleString()} CPU ${core(n)}`

/** What a step may use: "Up to 1 CPU core · 512 MB memory · 2,048 MB
 * scratch", or '' when nothing is said. */
export function resourcesText(r: {
  cpu?: number | null
  memory_mb?: number | null
  scratch_mb?: number | null
}): string {
  const parts = [
    r.cpu != null && cores(r.cpu),
    r.memory_mb != null && `${r.memory_mb.toLocaleString()} MB memory`,
    r.scratch_mb != null && `${r.scratch_mb.toLocaleString()} MB scratch`,
  ].filter(Boolean) as string[]
  return parts.length ? `Up to ${parts.join(' · ')}` : ''
}

/** CPU time and what it averages to over `seconds`: "CPU time 1.8 s, about
 * 0.59 of 1 core". */
export function cpuTimeText(
  cpuSeconds: number,
  seconds?: number | null,
  given?: number | null,
): string {
  const time = `CPU time ${shortSecs(cpuSeconds)}`
  if (!seconds || seconds <= 0) return time
  const avg = (cpuSeconds / seconds).toFixed(2)
  const of = given != null ? ` of ${given} ${core(given)}` : ' cores'
  return `${time}, about ${avg}${of}`
}

/** The busiest step's CPU on average: "0.59 of 1 core on average". */
export function cpuAverageText(used: number, given?: number | null): string {
  const of = given != null ? ` of ${given} ${core(given)}` : ` ${core(used)}`
  return `${used.toFixed(2)}${of} on average`
}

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
