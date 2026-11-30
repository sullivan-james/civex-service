/** One colour for each step, in step order, from a fixed palette of 8 hues that
 * stay apart for common colour blindness. Each has a tint (`bg`), a text colour
 * (`fg`) that meets AA on it, and a strong edge. Written with `light-dark()`
 * from the light and dark values below, so a chip looks the same wherever it is
 * used and both modes are covered. The record's own things are neutral. The
 * step's number always sits beside the colour: colour is never the only cue. */
export interface StepColor {
  bg: string
  fg: string
  edge: string
}

type Pair = [light: string, dark: string]
interface Hue {
  bg: Pair
  fg: Pair
  edge: Pair
}

export const HUES: Hue[] = [
  {
    bg: ['#dbeafe', '#1e3a5f'],
    fg: ['#1e3a8a', '#bfdbfe'],
    edge: ['#2563eb', '#60a5fa'],
  },
  {
    bg: ['#ffedd5', '#4a2511'],
    fg: ['#7c2d12', '#fed7aa'],
    edge: ['#ea580c', '#fb923c'],
  },
  {
    bg: ['#dcfce7', '#14391f'],
    fg: ['#14532d', '#bbf7d0'],
    edge: ['#16a34a', '#4ade80'],
  },
  {
    bg: ['#fee2e2', '#4c1d1d'],
    fg: ['#7f1d1d', '#fecaca'],
    edge: ['#dc2626', '#f87171'],
  },
  {
    bg: ['#ede9fe', '#2e1f5c'],
    fg: ['#4c1d95', '#ddd6fe'],
    edge: ['#7c3aed', '#a78bfa'],
  },
  {
    bg: ['#fef9c3', '#422e0a'],
    fg: ['#713f12', '#fef08a'],
    edge: ['#ca8a04', '#facc15'],
  },
  {
    bg: ['#cffafe', '#123e4a'],
    fg: ['#164e63', '#a5f3fc'],
    edge: ['#0891b2', '#22d3ee'],
  },
  {
    bg: ['#fce7f3', '#4a1630'],
    fg: ['#831843', '#fbcfe8'],
    edge: ['#db2777', '#f472b6'],
  },
]

/** The record's own fields and files. */
export const NEUTRAL: Hue = {
  bg: ['#f3f1ec', '#302b27'],
  fg: ['#3b342d', '#e8e0d6'],
  edge: ['#8a8174', '#9a8f80'],
}

const pair = ([light, dark]: Pair) => `light-dark(${light}, ${dark})`

/** The colours of step number `n` (from 1), or of the record when null. */
export function stepColor(n: number | null): StepColor {
  const h = n === null ? NEUTRAL : HUES[(n - 1) % HUES.length]
  return { bg: pair(h.bg), fg: pair(h.fg), edge: pair(h.edge) }
}

/** Inline style of a chip of step `n`. */
export function chipStyle(n: number | null) {
  const c = stepColor(n)
  return {
    backgroundColor: c.bg,
    color: c.fg,
    borderColor: c.edge,
  } as const
}

function channel(v: number): number {
  const s = v / 255
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
}

/** WCAG contrast ratio of two `#rrggbb` colours. */
export function contrast(a: string, b: string): number {
  const lum = (hex: string) => {
    const n = parseInt(hex.slice(1), 16)
    return (
      0.2126 * channel((n >> 16) & 255) +
      0.7152 * channel((n >> 8) & 255) +
      0.0722 * channel(n & 255)
    )
  }
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}
