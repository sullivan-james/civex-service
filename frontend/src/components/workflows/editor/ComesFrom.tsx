import { useState } from 'react'
import { Button } from '../../ui'
import type { IOSpec } from '../../../api/steps'
import type { DraftStep } from '../../../utils/workflowModel'
import { inputLabel } from '../../../utils/pluginSettings'
import { SourceCard, SourceChooser, useSources } from './SourceChooser'

/** What a step uses, each read in full ("calls: a table from Step 1 · find ·
 * 18 rows") with the one chooser behind Change and + Add input, and what it
 * repeats over. A built-in step has fixed inputs (`specs`); commands choose
 * their own. */
export function ComesFrom({
  step,
  index,
  content,
  scripts,
  specs,
  onChange,
}: {
  step: DraftStep
  index: number
  content: string
  scripts: Record<string, string>
  /** The inputs of a built-in step; none for commands. */
  specs?: IOSpec[]
  onChange: (step: DraftStep) => void
}) {
  // Which input the chooser is open for: a name, '+' for a new one, or the loop.
  const [open, setOpen] = useState<string | null>(null)
  const want =
    open === 'loop'
      ? 'table'
      : specs?.find((s) => s.name === open)?.type === 'table'
        ? 'table'
        : specs?.find((s) => s.name === open)?.type === 'files'
          ? 'files'
          : null
  const { data: groups } = useSources(content, scripts, index, want)
  const names = specs
    ? specs.map((s) => s.name)
    : Object.keys(step.inputs).filter((n) => step.inputs[n])

  function pick(ref: string) {
    if (open === 'loop') onChange({ ...step, forEach: ref })
    else {
      const name =
        open === '+' || open === null
          ? uniqueName(ref.split('.')[1], Object.keys(step.inputs))
          : open
      onChange({ ...step, inputs: { ...step.inputs, [name]: ref } })
    }
    setOpen(null)
  }

  return (
    <section aria-label="Comes from" className="space-y-2">
      <h3 className="text-xs font-semibold uppercase text-fg-subtle">
        Comes from
      </h3>
      {names.map((n) => {
        const ref = step.inputs[n]
        return (
          <div key={n} className="flex flex-wrap items-center gap-2">
            {ref ? (
              <SourceCard
                name={n}
                refValue={ref}
                groups={groups}
                onChange={() => setOpen(n)}
              />
            ) : (
              <Button size="sm" onClick={() => setOpen(n)}>
                Choose{' '}
                {specs?.find((s) => s.name === n)
                  ? inputLabel(specs.find((s) => s.name === n)!).toLowerCase()
                  : n}
              </Button>
            )}
          </div>
        )
      })}
      {step.forEach && (
        <SourceCard
          name="for each row of"
          refValue={step.forEach}
          groups={groups}
          onChange={() => setOpen('loop')}
        />
      )}
      {!specs && (
        <div className="flex gap-3">
          <button
            type="button"
            className="text-sm text-accent"
            onClick={() => setOpen('+')}
          >
            + Add input
          </button>
          {!step.forEach && (
            <button
              type="button"
              className="text-sm text-accent"
              onClick={() => setOpen('loop')}
            >
              + Repeat for each…
            </button>
          )}
        </div>
      )}
      {open !== null && (
        <SourceChooser
          groups={groups}
          onPick={pick}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  )
}

function uniqueName(base: string, taken: string[]): string {
  if (!taken.includes(base)) return base
  for (let n = 2; ; n++)
    if (!taken.includes(`${base}_${n}`)) return `${base}_${n}`
}
