import { TriggerPopover } from '../../ui'
import type { IOSpec } from '../../../api/steps'
import type { DraftStep } from '../../../utils/workflowModel'
import { inputLabel } from '../../../utils/pluginSettings'
import { InputSlot, SourceMenu, useSources } from './SourceChooser'

/** What a step uses, each input a slot ("contour: [ table from Read CSV ▾ ]")
 * that opens the grouped menu of what is available; + Add input picks from
 * the same menu and names the input after what was picked. A built-in step
 * has fixed inputs (`specs`); commands choose their own. */
export function ComesFrom({
  step,
  index,
  content,
  scripts,
  specs,
  onChange,
  given,
}: {
  /** What civex gives the step itself, said in words (not a slot). */
  given?: string
  step: DraftStep
  index: number
  content: string
  scripts: Record<string, string>
  /** The inputs of a built-in step; none for commands. */
  specs?: IOSpec[]
  onChange: (step: DraftStep) => void
}) {
  // One listing for every slot; a slot greys out what is the wrong kind.
  const { data: groups } = useSources(content, scripts, index)
  const names = specs
    ? specs.map((s) => s.name)
    : Object.keys(step.inputs).filter((n) => step.inputs[n])
  const specOf = (n: string) => specs?.find((s) => s.name === n)
  const kindsOf = (n: string) => {
    const t = specOf(n)?.type
    return t === 'table' ? ['table'] : t === 'files' ? ['files'] : undefined
  }
  // An input's name is said only when there is more than one, as a plain label;
  // a commands step's input is always named (the code reads it by that name).
  const label = (n: string) => {
    const spec = specOf(n)
    if (!spec) return n
    return names.length > 1 ? inputLabel(spec) : undefined
  }

  function pick(name: string | null, ref: string) {
    const key =
      name ?? uniqueName(ref.split('.')[1] ?? 'input', Object.keys(step.inputs))
    onChange({ ...step, inputs: { ...step.inputs, [key]: ref } })
  }

  function remove(name: string) {
    const rest = { ...step.inputs }
    delete rest[name]
    onChange({ ...step, inputs: rest })
  }

  return (
    <section aria-label="Gets" className="space-y-2">
      <h3 className="text-xs font-semibold uppercase text-fg-subtle">Gets</h3>
      {given && <p className="text-sm text-fg-muted">{given}</p>}
      {names.map((n) => (
        <InputSlot
          key={n}
          name={label(n)}
          refValue={step.inputs[n] || undefined}
          groups={groups}
          kinds={kindsOf(n)}
          empty={
            specOf(n)
              ? `Choose ${inputLabel(specOf(n)!).toLowerCase()}`
              : 'Choose'
          }
          onPick={(ref) => pick(n, ref)}
          onRemove={specs ? undefined : () => remove(n)}
        />
      ))}
      {!specs && names.length === 0 && (
        <p className="text-sm text-fg-muted">Uses nothing yet</p>
      )}
      {!specs && (
        <TriggerPopover
          label="Add input"
          trigger={({ toggle, open }) => (
            <button
              type="button"
              aria-haspopup="menu"
              aria-expanded={open}
              className="text-sm text-accent"
              onClick={toggle}
            >
              + Add input
            </button>
          )}
        >
          {(close) => (
            <SourceMenu
              groups={groups}
              onPick={(ref) => {
                pick(null, ref)
                close()
              }}
            />
          )}
        </TriggerPopover>
      )}
    </section>
  )
}

function uniqueName(base: string, taken: string[]): string {
  if (!taken.includes(base)) return base
  for (let n = 2; ; n++)
    if (!taken.includes(`${base}_${n}`)) return `${base}_${n}`
}
