import { useState, type ReactNode } from 'react'
import type { StepFlow as Flow } from '../../../utils/workflowFlow'

export interface FlowFocus {
  step: string
  output: string
}

/** The most chips shown before "+N more"; past it the list can be filtered. */
const SHOWN = 8

/** A row of chips: the first few, then "+N more", which opens the rest in a
 * scrolling list with a filter. */
function Chips({
  label,
  items,
  name,
  render,
}: {
  label: string
  items: string[]
  name: (item: string) => string
  render: (item: string, i: number) => ReactNode
}) {
  const [all, setAll] = useState(false)
  const [q, setQ] = useState('')
  const shown = all
    ? items.filter((x) => name(x).toLowerCase().includes(q.toLowerCase()))
    : items.slice(0, SHOWN)
  return (
    <div className="flex flex-wrap items-center gap-1">
      <span className="w-10">{label}</span>
      {all && items.length > SHOWN && (
        <input
          aria-label={`Filter ${label}`}
          className="h-6 w-32 rounded border border-border px-1 text-xs"
          placeholder="Filter"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      )}
      <div
        className={`flex flex-wrap items-center gap-1 ${all && items.length > SHOWN ? 'max-h-32 w-full overflow-auto' : ''}`}
      >
        {shown.map((x) => render(x, items.indexOf(x)))}
      </div>
      {items.length > SHOWN && (
        <button
          type="button"
          className="text-xs text-accent"
          onClick={() => setAll((a) => !a)}
        >
          {all ? 'Fewer' : `+${items.length - SHOWN} more`}
        </button>
      )}
    </div>
  )
}

/** What a step gets and gives, as chips. Pointing at an output marks where
 * it is used; pointing at an input marks where it comes from. */
export function StepFlow({
  step,
  flow,
  focus,
  onFocus,
}: {
  step: string
  flow: Flow
  focus: FlowFocus | null
  onFocus: (focus: FlowFocus | null) => void
}) {
  if (flow.gets.length === 0 && flow.gives.length === 0) return null
  const chip = 'rounded border px-1.5 py-0.5 text-xs font-mono'
  const on = 'border-accent bg-accent-subtle text-fg'
  const off = 'border-border bg-canvas-subtle text-fg-muted'
  return (
    <div className="space-y-1 text-xs text-fg-muted">
      {flow.gets.length > 0 && (
        <Chips
          label="Gets"
          items={flow.gets.map((g) => g.name)}
          name={(n) => n}
          render={(n, i) => {
            const g = flow.gets[i]
            const hit =
              g.from !== null &&
              focus?.step === g.from &&
              focus.output === g.output
            return (
              <span
                key={i}
                className={`${chip} ${hit ? on : off}`}
                onMouseEnter={() =>
                  g.from &&
                  g.output &&
                  onFocus({ step: g.from, output: g.output })
                }
                onMouseLeave={() => onFocus(null)}
              >
                {n}
                {g.from ? ` ← ${g.from}` : ''}
              </span>
            )
          }}
        />
      )}
      {flow.gives.length > 0 && (
        <Chips
          label="Gives"
          items={flow.gives}
          name={(n) => n}
          render={(o) => {
            const hit = focus?.step === step && focus.output === o
            return (
              <span
                key={o}
                tabIndex={0}
                className={`${chip} ${hit ? on : off}`}
                onMouseEnter={() => onFocus({ step, output: o })}
                onMouseLeave={() => onFocus(null)}
                onFocus={() => onFocus({ step, output: o })}
                onBlur={() => onFocus(null)}
              >
                {o}
              </span>
            )
          }}
        />
      )}
    </div>
  )
}
