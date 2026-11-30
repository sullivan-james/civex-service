import { useState } from 'react'
import { Input, Select } from '../../ui'

/** The fields whose change starts it: up to 6 as chips, then "+N more", which
 * opens the rest in place with a filter. Nothing chosen means any field. */
export function WatchFields({
  options,
  value,
  onChange,
}: {
  options: { value: string; label: string }[]
  value: string[]
  onChange: (next: string[]) => void
}) {
  const [all, setAll] = useState(false)
  const [q, setQ] = useState('')
  const label = (v: string) => options.find((o) => o.value === v)?.label ?? v
  const shown = (
    all
      ? value.filter((v) => label(v).toLowerCase().includes(q.toLowerCase()))
      : value.slice(0, 6)
  ) as string[]
  const left = options.filter((o) => !value.includes(o.value))
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1">
        {value.length === 0 && (
          <span className="text-sm text-fg-muted">Any field</span>
        )}
        {shown.map((v) => (
          <button
            key={v}
            type="button"
            title="Remove"
            className="rounded-full border border-border bg-canvas-subtle px-2 py-0.5 text-xs"
            onClick={() => onChange(value.filter((x) => x !== v))}
          >
            {label(v)} ×
          </button>
        ))}
        {value.length > 6 && (
          <button
            type="button"
            className="text-xs text-accent"
            onClick={() => setAll((a) => !a)}
          >
            {all ? 'Fewer' : `+${value.length - 6} more`}
          </button>
        )}
      </div>
      {all && value.length > 8 && (
        <Input
          size="sm"
          aria-label="Filter fields"
          placeholder="Filter"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="w-48"
        />
      )}
      {left.length > 0 && (
        <Select
          size="sm"
          aria-label="Add a field to watch"
          value=""
          onChange={(e) =>
            e.target.value && onChange([...value, e.target.value])
          }
        >
          <option value="">Add a field…</option>
          {left.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
      )}
    </div>
  )
}
