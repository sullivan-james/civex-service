import type { StepFlow as Flow } from '../../../utils/workflowFlow'

export interface FlowFocus {
  step: string
  output: string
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
        <div className="flex flex-wrap items-center gap-1">
          <span className="w-10">Gets</span>
          {flow.gets.map((g, i) => {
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
                {g.name}
                {g.from ? ` ← ${g.from}` : ''}
              </span>
            )
          })}
        </div>
      )}
      {flow.gives.length > 0 && (
        <div className="flex flex-wrap items-center gap-1">
          <span className="w-10">Gives</span>
          {flow.gives.map((o) => {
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
          })}
        </div>
      )}
    </div>
  )
}
