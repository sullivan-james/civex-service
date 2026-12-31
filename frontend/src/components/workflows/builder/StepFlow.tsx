import type { StepFlow as Flow } from '../../../utils/workflowFlow'
import { chipStyle } from '../../../utils/stepColors'
import { cameFrom } from '../editor/PortPicker'

const chip =
  'max-w-full rounded border px-1.5 py-0.5 text-xs [overflow-wrap:anywhere]'
const on = 'ring-2 ring-offset-1 ring-fg'

/** What a step gets and gives, as chips. A chip wears the colour of the step
 * that gives it; one nothing takes is dimmed. Pointing at a chip marks the
 * same port everywhere (`focus`). */
export function StepFlow({
  index,
  flows,
  focus,
  onFocus,
  saves,
}: {
  /** The step's place, from 0. */
  index: number
  flows: Flow[]
  /** The port pointed at. */
  focus: string | null
  onFocus: (port: string | null) => void
  /** A Save step says so in one chip ("Saves Selections"). */
  saves?: string
}) {
  const { gets, gives } = flows[index]
  if (gets.length === 0 && gives.length === 0 && !saves) return null
  const used = new Set(flows.flatMap((f) => f.gets.map((g) => g.port?.name)))
  const row = 'flex flex-wrap items-center gap-1'
  return (
    <div className="space-y-1 text-xs text-fg-muted">
      {gets.length > 0 && (
        <div className={row}>
          <span className="w-16">Gets</span>
          {gets.map(({ name, port }) => (
            <span
              key={name}
              className={`${chip} ${port && focus === port.name ? on : ''} ${port ? '' : 'text-danger'}`}
              style={chipStyle(
                port && port.from !== null ? port.from + 1 : null,
              )}
              onMouseEnter={() => port && onFocus(port.name)}
              onMouseLeave={() => onFocus(null)}
            >
              {name} · {port ? cameFrom(port) : 'no step above gives it'}
            </span>
          ))}
        </div>
      )}
      {(gives.length > 0 || saves) && (
        <div className={row}>
          <span className="w-16">Gives</span>
          {saves && (
            <span className={chip} style={chipStyle(index + 1)}>
              {saves}
            </span>
          )}
          {gives.map((p) => (
            <span
              key={p.name}
              className={`${chip} ${focus === p.name ? on : ''} ${used.has(p.name) ? '' : 'opacity-50'}`}
              style={chipStyle(index + 1)}
              onMouseEnter={() => onFocus(p.name)}
              onMouseLeave={() => onFocus(null)}
            >
              {p.name}
              {p.kind && ` · ${p.kind}`}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
