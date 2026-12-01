import { useState, type ReactNode } from 'react'
import type { StepFlow as Flow } from '../../../utils/workflowFlow'
import type { DraftStep } from '../../../utils/workflowModel'
import { chipStyle } from '../../../utils/stepColors'

export interface FlowFocus {
  step: string
  output: string
}

/** The `step.output` things that something uses. */
function usedOutputs(flows: Flow[], steps: DraftStep[]): Set<string> {
  const used = new Set<string>()
  flows.forEach((f) =>
    f.gets.forEach((g) => {
      if (g.from && g.output && steps.some((s) => s.id === g.from))
        used.add(`${g.from}.${g.output}`)
    }),
  )
  return used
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
      <span className="w-16">{label}</span>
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
  preview,
  saves,
  updates,
  takes,
  start = 'the record',
}: {
  /** A code step's changes to records, given to Apply ("Changes"): shown, never picked. */
  updates?: string
  /** What something not from a step comes from ("the record", "the
   * upload"). */
  start?: string
  /** What an Apply step takes, in words ("Saves changes from: a, b"). */
  takes?: string
  /** The last Try's short preview of `step.output` ("18 rows"), if any. */
  preview?: (ref: string) => string | null
  /** A built-in step that saves records says so in one chip ("Saves Selections"). */
  saves?: string
  step: string
  flow: Flow
  flows: Flow[]
  steps: DraftStep[]
  focus: FlowFocus | null
  onFocus: (focus: FlowFocus | null) => void
}) {
  if (flow.gets.length === 0 && flow.gives.length === 0) return null
  const used = usedOutputs(flows, steps)
  const at = (id: string) => steps.findIndex((s) => s.id === id)
  // The colour of the step something comes from (the record: neutral).
  const colorOf = (from: string | null) => {
    const i = from ? at(from) : -1
    return chipStyle(i >= 0 ? i + 1 : null)
  }
  const own = steps.find((s) => s.id === step)
  const usedHere = flow.gives.filter((o) => used.has(`${step}.${o}`))
  // A commands step declared what it gives; a built-in step's many results
  // are shown only when used.
  const gives = own?.run
    ? flow.gives
    : [...usedHere, ...flow.gives.filter((o) => !usedHere.includes(o))]
  const limit = own?.run ? 8 : usedHere.length
  const chip =
    'max-w-full rounded border px-1.5 py-0.5 text-xs [overflow-wrap:anywhere]'
  const on = 'ring-2 ring-offset-1 ring-fg'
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
                ? ` · from step ${at(g.from) + 1}`
                : ` · from ${start}`
            return (
              <span
                key={i}
                className={`${chip} ${hit ? on : ''}`}
                style={colorOf(g.from)}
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
      {takes && (
        <div className="flex min-w-0 flex-wrap items-center gap-1">
          <span className="w-16 shrink-0">Gets</span>
          <span>{takes}</span>
        </div>
      )}
      {updates && !saves && (
        <div className="flex min-w-0 flex-wrap items-center gap-1">
          <span className="w-16 shrink-0">Gives</span>
          <span className={chip} style={chipStyle(at(step) + 1)}>
            {at(step) + 1} · {updates}
          </span>
        </div>
      )}
      {saves && (
        <div className="flex min-w-0 flex-wrap items-center gap-1">
          <span className="w-16 shrink-0">Gives</span>
          <span className={chip} style={chipStyle(at(step) + 1)}>
            {at(step) + 1} · {saves}
          </span>
        </div>
      )}
      {!saves && gives.length > 0 && (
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
                className={`${chip} ${hit ? on : ''} ${used.has(key) ? '' : 'opacity-50'}`}
                style={chipStyle(at(step) + 1)}
                onMouseEnter={() => onFocus({ step, output: o })}
                onMouseLeave={() => onFocus(null)}
                onFocus={() => onFocus({ step, output: o })}
                onBlur={() => onFocus(null)}
              >
                {at(step) + 1} · {o}
                {preview?.(`${step}.${o}`) && ` · ${preview(`${step}.${o}`)}`}
              </span>
            )
          }}
        />
      )}
    </div>
  )
}
