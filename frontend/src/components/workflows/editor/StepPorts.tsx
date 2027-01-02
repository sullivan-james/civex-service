import { useState } from 'react'
import {
  Checkbox,
  IconButton,
  Input,
  Problem,
  Select,
  TriggerPopover,
} from '../../ui'
import { X } from '../../ui/icons'
import type { Slot } from '../../../api/steps'
import type { Port } from '../../../utils/stepPorts'
import {
  isCode,
  newStepId,
  type DraftGive,
  type DraftStep,
  type PortKind,
} from '../../../utils/workflowModel'
import { PortMenu, PortSlot } from './PortPicker'

const h = 'text-xs font-semibold uppercase text-fg-subtle'
const PORT_NAME = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/

/** What a step gets. One of civex's own steps has its own slots; a command
 * takes any ports, each under the name its script reads it by. */
export function Gets({
  step,
  ports,
  slots,
  onChange,
}: {
  step: DraftStep
  /** What the steps above give. */
  ports: Port[]
  /** What one of civex's own steps takes. */
  slots?: Slot[]
  onChange: (step: DraftStep) => void
}) {
  if (slots && slots.length === 0) return null
  const set = (slot: string, port: string | null) => {
    const gets = { ...step.gets }
    if (port === null) delete gets[slot]
    else gets[slot] = port
    onChange({ ...step, gets })
  }
  const names = slots?.map((s) => s.name) ?? Object.keys(step.gets)
  const some = Object.keys(step.gets).length > 0
  return (
    <section aria-label="Gets" className="space-y-2">
      <h3 className={h}>Gets</h3>
      {names.map((name) => {
        const slot = slots?.find((s) => s.name === name)
        return (
          <PortSlot
            key={name}
            name={
              names.length > 1 || !slot ? (
                <span className="font-mono text-xs" title={slot?.description}>
                  {name}
                </span>
              ) : undefined
            }
            taken={step.gets[name] || undefined}
            ports={ports}
            kind={slot?.kind}
            empty={slot && !slot.required && some ? 'None' : undefined}
            onPick={(p) => set(name, p.name)}
            onRemove={slot?.required ? undefined : () => set(name, null)}
          />
        )
      })}
      {!slots && (
        <TriggerPopover
          label="Add what it gets"
          trigger={({ toggle, open }) => (
            <button
              type="button"
              aria-haspopup="menu"
              aria-expanded={open}
              className="text-sm text-accent"
              onClick={toggle}
            >
              + Get something
            </button>
          )}
        >
          {(close) => (
            <PortMenu
              ports={ports}
              onPick={(p) => {
                set(newStepId(p.name, names), p.name)
                close()
              }}
            />
          )}
        </TriggerPopover>
      )}
    </section>
  )
}

/** What a step gives the steps below, by name. A command says each one's
 * kind; one of civex's own steps gives its own, renamed here if need be. A
 * kept one can be downloaded from the run. */
export function Gives({
  step,
  shown,
  taken,
  onRename,
  onChange,
}: {
  step: DraftStep
  /** What it gives now. */
  shown: Omit<Port, 'from'>[]
  /** Every port name in the workflow. */
  taken: string[]
  /** Rename one, here and in the steps that get it. */
  onRename: (from: string, to: string) => void
  onChange: (step: DraftStep) => void
}) {
  const code = isCode(step)
  // Why a name typed was not taken; the old one is back in its box.
  const [refused, setRefused] = useState<string | null>(null)
  if (!code && shown.length === 0) return null
  // (one that gives all of its own names none of them: say them to change one)
  const gives: Record<string, DraftGive> = Object.fromEntries(
    shown.map((p) => [p.name, step.gives[p.name] ?? { slot: p.name }]),
  )
  const set = (name: string, give: DraftGive | null) => {
    const next = { ...gives }
    if (give) next[name] = give
    else delete next[name]
    onChange({ ...step, gives: next })
  }
  const add = () =>
    set(newStepId(shown.length ? 'result' : 'results', taken), {
      kind: 'table',
    })
  return (
    <section aria-label="Gives" className="space-y-2">
      <h3 className={h}>Gives</h3>
      {shown.map((p, i) => (
        // By place: the name is what is being typed.
        <div key={i} className="flex flex-wrap items-center gap-2 text-sm">
          <Input
            size="sm"
            aria-label={`Name of what it gives ${i + 1}`}
            className="w-40 font-mono"
            defaultValue={p.name}
            key={p.name}
            onBlur={(e) => {
              const to = e.target.value.trim()
              setRefused(null)
              if (to === p.name) return
              if (PORT_NAME.test(to) && !taken.includes(to)) {
                onRename(p.name, to)
                return
              }
              e.target.value = p.name
              setRefused(
                !to
                  ? 'It needs a name.'
                  : taken.includes(to)
                    ? `“${to}” is already used in this workflow.`
                    : `“${to}” can’t be a name: use letters, digits, _ and -, starting with a letter.`,
              )
            }}
            onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
          />
          {code ? (
            <Select
              size="sm"
              aria-label={`Kind of ${p.name}`}
              value={p.kind ?? ''}
              onValue={(v) =>
                set(p.name, {
                  ...gives[p.name],
                  kind: v as PortKind,
                })
              }
            >
              <option value="table">table</option>
              <option value="files">files</option>
              <option value="value">value</option>
            </Select>
          ) : (
            <span className="text-xs text-fg-muted">{p.kind}</span>
          )}
          <label className="flex items-center gap-1">
            <Checkbox
              aria-label={`Keep ${p.name} with the run`}
              checked={!!gives[p.name].keep}
              onChange={(e) => {
                const { keep: _, ...rest } = gives[p.name]
                set(p.name, e.target.checked ? { ...rest, keep: true } : rest)
              }}
            />
            Keep to download
          </label>
          {code && (
            <IconButton
              icon={X}
              size="sm"
              aria-label={`Stop giving ${p.name}`}
              onClick={() => set(p.name, null)}
            />
          )}
        </div>
      ))}
      <Problem of={refused} />
      {code && (
        <button type="button" className="text-sm text-accent" onClick={add}>
          + Give something
        </button>
      )}
    </section>
  )
}
