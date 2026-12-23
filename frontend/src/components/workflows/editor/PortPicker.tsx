import type { ReactNode } from 'react'
import { TriggerPopover } from '../../ui'
import { chipStyle } from '../../../utils/stepColors'
import { fits, type Port } from '../../../utils/stepPorts'
import type { PortKind } from '../../../utils/workflowModel'

const NEEDS: Record<PortKind, string> = {
  table: 'needs a table',
  files: 'needs files',
  value: 'needs a value',
}

/** Where a port comes from: "step 2", or "given at start". */
export const cameFrom = (port: Port) =>
  port.from === null ? 'given at start' : `from step ${port.from + 1}`

/** The ports a step can take, grouped by the step that gives them; one of the
 * wrong kind is greyed with what is needed. */
export function PortMenu({
  ports,
  kind,
  current,
  onPick,
  onRemove,
}: {
  ports: Port[]
  /** Only this kind can be chosen. */
  kind?: PortKind
  current?: string
  onPick: (port: Port) => void
  /** Offered at the bottom when the port can be taken away. */
  onRemove?: () => void
}) {
  const groups = [...new Set(ports.map((p) => p.from))]
  return (
    <div className="w-80 space-y-3">
      {groups.map((from) => (
        <section
          key={String(from)}
          className="space-y-1"
          aria-label={from === null ? 'Given at start' : `Step ${from + 1}`}
        >
          <h4
            className="inline-block rounded px-2 py-0.5 text-xs font-semibold"
            style={chipStyle(from === null ? null : from + 1)}
          >
            {from === null ? 'Given at start' : `Step ${from + 1}`}
          </h4>
          <ul className="space-y-0.5">
            {ports
              .filter((p) => p.from === from)
              .map((p) => (
                <li key={p.name}>
                  <button
                    type="button"
                    role="menuitemradio"
                    aria-checked={p.name === current}
                    disabled={!fits(kind, p)}
                    onClick={() => onPick(p)}
                    className="flex w-full flex-wrap items-center gap-2 rounded px-2 py-1 text-left text-sm hover:bg-canvas-subtle disabled:cursor-not-allowed disabled:opacity-50 aria-checked:bg-canvas-subtle"
                  >
                    <span className="font-mono text-xs [overflow-wrap:anywhere]">
                      {p.name}
                    </span>
                    <span className="text-xs text-fg-muted">{p.kind}</span>
                    {!fits(kind, p) && kind && (
                      <span className="text-xs text-fg-subtle">
                        {NEEDS[kind]}
                      </span>
                    )}
                  </button>
                </li>
              ))}
          </ul>
        </section>
      ))}
      {ports.length === 0 && (
        <p className="text-sm text-fg-muted">
          No step above gives anything yet.
        </p>
      )}
      {onRemove && (
        <button
          type="button"
          className="block w-full rounded px-2 py-1 text-left text-sm text-danger hover:bg-canvas-subtle"
          onClick={onRemove}
        >
          Take nothing here
        </button>
      )}
    </div>
  )
}

/** One port a step takes, as a slot that opens the menu:
 * "rows: [ means · from step 2 ▾ ]". */
export function PortSlot({
  name,
  taken,
  ports,
  kind,
  empty = 'Choose…',
  onPick,
  onRemove,
}: {
  /** The step's own name for it, said before the slot. */
  name?: ReactNode
  /** The port taken now. */
  taken: string | undefined
  ports: Port[]
  kind?: PortKind
  /** Said while nothing is taken. */
  empty?: string
  onPick: (port: Port) => void
  onRemove?: () => void
}) {
  const port = ports.find((p) => p.name === taken)
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {name}
      <TriggerPopover
        label="Choose what it gets"
        trigger={({ toggle, open }) => (
          <button
            type="button"
            aria-haspopup="menu"
            aria-expanded={open}
            onClick={toggle}
            className="flex min-w-0 max-w-full items-center gap-2 rounded-md border border-l-4 bg-canvas px-2 py-1 text-left hover:bg-canvas-subtle"
            style={{
              borderLeftColor: chipStyle(
                port && port.from !== null ? port.from + 1 : null,
              ).borderColor,
            }}
          >
            <span
              className={`min-w-0 truncate ${port ? '' : taken ? 'text-danger' : 'text-fg-muted'}`}
            >
              {port
                ? `${port.name} · ${cameFrom(port)}`
                : taken
                  ? `${taken} · no step above gives it`
                  : empty}
            </span>
            <span aria-hidden className="text-fg-subtle">
              ▾
            </span>
          </button>
        )}
      >
        {(close) => (
          <PortMenu
            ports={ports}
            kind={kind}
            current={taken}
            onPick={(p) => {
              onPick(p)
              close()
            }}
            onRemove={
              onRemove && taken
                ? () => {
                    onRemove()
                    close()
                  }
                : undefined
            }
          />
        )}
      </TriggerPopover>
    </div>
  )
}
