import { useState, type ReactNode } from 'react'
import type { StepFlow as Flow } from '../../../utils/workflowFlow'
import type { DraftStep } from '../../../utils/workflowModel'

export interface FlowFocus {
  step: string
  output: string
}

/** One colour for each thing a step gives, shared by the chip that gives it and
 * every chip that gets it, so the link between them can be followed by eye. */
const TAGS = [
  'border-blue-500',
  'border-emerald-500',
  'border-amber-500',
  'border-fuchsia-500',
  'border-cyan-500',
  'border-rose-500',
]

/** The colour index of each `step.output` that something uses, in the order
 * they are first used. */
function tagsOf(flows: Flow[], steps: DraftStep[]): Map<string, number> {
  const tags = new Map<string, number>()
  flows.forEach((f) =>
    f.gets.forEach((g) => {
      if (g.from && g.output && steps.some((s) => s.id === g.from)) {
        const key = `${g.from}.${g.output}`
        if (!tags.has(key)) tags.set(key, tags.size)
      }
    }),
  )
  return tags
}

/** A row of chips: the first `limit`, then "+N more", which opens the rest in a
 * scrolling list with a filter once there are many. */
function Chips({
  label,
  items,
  limit,
  render,
}: {
  label: string
  items: string[]
  limit: number
  render: (item: string, i: number) => ReactNode
}) {
  const [all, setAll] = useState(false)
  const [q, setQ] = useState('')
  const filtering = all && items.length > 8
  const shown = all
    ? items.filter((x) => x.toLowerCase().includes(q.toLowerCase()))
    : items.slice(0, limit)
  return (
    <div className="flex flex-wrap items-center gap-1">
      <span className="w-10">{label}</span>
      {filtering && (
        <input
          aria-label={`Filter ${label}`}
          className="h-6 w-32 rounded border border-border px-1 text-xs"
          placeholder="Filter"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      )}
      <div
        className={`flex flex-wrap items-center gap-1 ${filtering ? 'max-h-32 w-full overflow-auto' : ''}`}
      >
        {shown.map((x) => render(x, items.indexOf(x)))}
      </div>
      {items.length > limit && (
        <button
          type="button"
          className="text-xs text-accent"
          onClick={() => setAll((a) => !a)}
        >
          {all ? 'Fewer' : `+${items.length - limit} more`}
        </button>
      )}
    </div>
  )
}

/** What a step gets and gives, as chips. A chip that gets something names where
 * it comes from ("the table · step 1") and wears the colour of what it gets;
 * what nothing uses is dimmed, and a built-in step shows only what is used
 * (the rest is behind "+N more"). Pointing at a chip marks its source and every
 * place it is used. */
export function StepFlow({
  step,
  flow,
  flows,
  steps,
  focus,
  onFocus,
}: {
  step: string
  flow: Flow
  flows: Flow[]
  steps: DraftStep[]
  focus: FlowFocus | null
  onFocus: (focus: FlowFocus | null) => void
}) {
  if (flow.gets.length === 0 && flow.gives.length === 0) return null
  const tags = tagsOf(flows, steps)
  const tag = (from: string | null, output: string | null) => {
    const n = from && output ? tags.get(`${from}.${output}`) : undefined
    return n === undefined ? 'border-border' : TAGS[n % TAGS.length]
  }
  const at = (id: string) => steps.findIndex((s) => s.id === id)
  const own = steps.find((s) => s.id === step)
  const used = flow.gives.filter((o) => tags.has(`${step}.${o}`))
  // A commands step declared what it gives; a built-in step's many results
  // are shown only when used.
  const gives = own?.run
    ? flow.gives
    : [...used, ...flow.gives.filter((o) => !used.includes(o))]
  const limit = own?.run ? 8 : used.length
  const chip = 'rounded border-2 px-1.5 py-0.5 text-xs font-mono'
  const on = 'bg-accent-subtle text-fg'
  const off = 'bg-canvas-subtle text-fg-muted'
  return (
    <div className="space-y-1 text-xs text-fg-muted">
      {flow.gets.length > 0 && (
        <Chips
          label="Gets"
          items={flow.gets.map((g) => g.name)}
          limit={8}
          render={(n, i) => {
            const g = flow.gets[i]
            const hit =
              g.from !== null &&
              focus?.step === g.from &&
              focus.output === g.output
            const where =
              g.from && at(g.from) >= 0
                ? ` · step ${at(g.from) + 1}`
                : ' · this record'
            return (
              <span
                key={i}
                className={`${chip} ${tag(g.from, g.output)} ${hit ? on : off}`}
                onMouseEnter={() =>
                  g.from &&
                  g.output &&
                  onFocus({ step: g.from, output: g.output })
                }
                onMouseLeave={() => onFocus(null)}
              >
                {n}
                {where}
              </span>
            )
          }}
        />
      )}
      {gives.length > 0 && (
        <Chips
          label="Gives"
          items={gives}
          limit={limit}
          render={(o) => {
            const key = `${step}.${o}`
            const hit = focus?.step === step && focus.output === o
            return (
              <span
                key={o}
                tabIndex={0}
                className={`${chip} ${tag(step, o)} ${hit ? on : off} ${tags.has(key) ? '' : 'opacity-50'}`}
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
