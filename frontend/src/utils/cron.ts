/** The `schedule` trigger's cron text (five fields, UTC) as the editor shows
 * it: a few plain choices, else the text itself. civex checks the same rules
 * when it saves (`workflows/schedule.py`); this is the early, inline answer. */

const RANGES: [number, number, string][] = [
  [0, 59, 'minute'],
  [0, 23, 'hour'],
  [1, 31, 'day of month'],
  [1, 12, 'month'],
  [0, 7, 'day of week'],
]

/** Why `text` isn't a cron schedule, or null when it is. */
export function cronProblem(text: string): string | null {
  const parts = text.trim().split(/\s+/).filter(Boolean)
  if (parts.length !== 5) {
    return `A schedule has five parts: minute hour day-of-month month day-of-week (this has ${parts.length}).`
  }
  for (let i = 0; i < 5; i++) {
    const [lo, hi, name] = RANGES[i]
    for (const part of parts[i].split(',')) {
      const [base, step, ...extra] = part.split('/')
      if (extra.length > 0 || (step !== undefined && !/^[1-9]\d*$/.test(step)))
        return `The ${name} part has a bad step: '${part}'.`
      if (base === '*') continue
      const m = /^(\d+)(?:-(\d+))?$/.exec(base)
      if (!m) return `The ${name} part can’t be read: '${part}'.`
      const start = Number(m[1])
      const end = m[2] === undefined ? start : Number(m[2])
      if (start < lo || end > hi || start > end)
        return `The ${name} part is outside ${lo}-${hi}: '${part}'.`
    }
  }
  return null
}

export const WEEKDAYS = [
  'Sunday',
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
]

export type Repeat =
  | { kind: 'hourly'; minute: number }
  | { kind: 'daily'; hour: number; minute: number }
  | { kind: 'weekly'; day: number; hour: number; minute: number }
  | { kind: 'custom'; text: string }

const int = /^\d+$/

/** The plain choice a cron text is, or `custom` for anything else. */
export function readRepeat(text: string): Repeat {
  const p = text.trim().split(/\s+/)
  if (
    p.length === 5 &&
    int.test(p[0]) &&
    p[2] === '*' &&
    p[3] === '*' &&
    Number(p[0]) <= 59
  ) {
    const minute = Number(p[0])
    if (p[1] === '*' && p[4] === '*') return { kind: 'hourly', minute }
    if (int.test(p[1]) && Number(p[1]) <= 23) {
      const hour = Number(p[1])
      if (p[4] === '*') return { kind: 'daily', hour, minute }
      if (int.test(p[4]) && Number(p[4]) <= 6)
        return { kind: 'weekly', day: Number(p[4]), hour, minute }
    }
  }
  return { kind: 'custom', text }
}

export function writeRepeat(r: Repeat): string {
  switch (r.kind) {
    case 'hourly':
      return `${r.minute} * * * *`
    case 'daily':
      return `${r.minute} ${r.hour} * * *`
    case 'weekly':
      return `${r.minute} ${r.hour} * * ${r.day}`
    case 'custom':
      return r.text
  }
}
