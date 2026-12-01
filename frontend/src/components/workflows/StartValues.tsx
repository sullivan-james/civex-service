import type { Workflow } from '../../api/workflows'
import { Input } from '../ui'
import type { AskedValue } from './Sample'

/** The values a workflow asks for when it is started, with their defaults. */
export function askedValues(wf: Workflow): AskedValue[] {
  return Object.entries(wf.inputs ?? {})
    .filter(([, i]) => i.type === 'value')
    .map(([name, i]) => ({
      name,
      label: i.label || name,
      default: i.default ?? null,
    }))
}

/** What each is filled in with at first: its default. */
export function prefilled(asked: AskedValue[]): Record<string, string> {
  return Object.fromEntries(
    asked.map((a) => [a.name, a.default == null ? '' : String(a.default)]),
  )
}

/** A field for each value asked for, filled in with its default. */
export function StartValueFields({
  asked,
  given,
  onChange,
}: {
  asked: AskedValue[]
  given: Record<string, string>
  onChange: (given: Record<string, string>) => void
}) {
  return (
    <>
      {asked.map((a) => (
        <label key={a.name} className="flex items-center gap-2 text-sm">
          <span className="text-fg-muted">{a.label}</span>
          <Input
            size="sm"
            className="w-32"
            value={given[a.name] ?? ''}
            onChange={(e) => onChange({ ...given, [a.name]: e.target.value })}
          />
        </label>
      ))}
    </>
  )
}
