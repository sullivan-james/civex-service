import type { Schema } from '../api/schemas'
import { displayLabel } from './naming'

const article = (word: string) => (/^[aeiou]/i.test(word) ? 'an' : 'a')

function list(words: string[]): string {
  if (words.length <= 1) return words.join('')
  return `${words.slice(0, -1).join(', ')} or ${words[words.length - 1]}`
}

/** One trigger line of a workflow ("record_updated on Selection (contour_file)")
 * as a sentence: "When a Selection's Contour File changes". A line it can't
 * read is returned as it is. */
export function startLine(line: string, schemas: Schema[] = []): string {
  if (line.startsWith('schedule')) return 'On a schedule'
  const after = /^after (.+) (succeeds|finishes)$/.exec(line)
  if (after) return `After ${after[1]} ${after[2]}`
  const m = /^record_(created|updated) on (\S+)(?: \((.*)\))?$/.exec(line)
  if (!m) return line
  const schema = schemas.find((s) => s.name === m[2])
  const kind = displayLabel(m[2], schema?.label)
  const a = article(kind)
  if (m[1] === 'created') return `When ${a} ${kind} is added`
  const fields = (m[3] ?? '')
    .split(',')
    .map((f) => f.trim())
    .filter(Boolean)
  if (fields.length === 0) return `When ${a} ${kind} changes`
  if (fields.length > 3)
    return `When any of ${fields.length} fields of ${a} ${kind} changes`
  const labels = fields.map((f) =>
    displayLabel(f, schema?.fields.find((x) => x.name === f)?.label),
  )
  return `When ${a} ${kind}’s ${list(labels)} changes`
}

/** What started a run (its `trigger`), in words. */
export const TRIGGER_LABELS: Record<string, string> = {
  record_created: 'Record added',
  record_updated: 'Record changed',
  schedule: 'On a schedule',
  workflow_finished: 'After another workflow',
  manual: 'By hand',
}

export const triggerText = (trigger: string): string =>
  TRIGGER_LABELS[trigger] ?? trigger

/** What starts a workflow, in words; "When you start it" when nothing else does. */
export function startsText(lines: string[], schemas: Schema[] = []): string[] {
  return lines.length === 0
    ? ['When you start it']
    : lines.map((l) => startLine(l, schemas))
}
