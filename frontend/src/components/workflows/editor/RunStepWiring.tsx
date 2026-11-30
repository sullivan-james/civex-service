import { useState } from 'react'
import { Field, Input, MultiPick, Select } from '../../ui'
import type { DraftStep } from '../../../utils/workflowModel'
import type { StepFlow } from '../../../utils/workflowFlow'

export interface Candidate {
  ref: string
  label: string
}

/** The outputs the steps before `index` give, to pick from. */
export function earlierOutputs(
  steps: DraftStep[],
  flows: StepFlow[],
  index: number,
): Candidate[] {
  return steps.slice(0, index).flatMap((s, j) =>
    flows[j].gives.map((o) => ({
      ref: `${s.id}.${o}`,
      label: `${o} (step ${j + 1})`,
    })),
  )
}

/** What a commands step gets from earlier steps, what it repeats over, and
 * what it gives: shown only when there is something to choose. */
export function RunStepWiring({
  step,
  earlier,
  onChange,
}: {
  step: DraftStep
  earlier: Candidate[]
  onChange: (step: DraftStep) => void
}) {
  const run = step.run!
  const refs = Object.values(step.inputs)
  return (
    <div className="space-y-3">
      {earlier.length > 0 && (
        <MultiPick
          label="Gets from earlier steps"
          options={earlier.map((c) => ({ value: c.ref, label: c.label }))}
          value={refs}
          onChange={(picked) =>
            onChange({
              ...step,
              inputs: Object.fromEntries(
                picked.map((r) => [r.split('.')[1], r]),
              ),
            })
          }
        />
      )}
      {earlier.length > 0 && (
        <Field label="Repeat for each item of">
          <Select
            size="sm"
            value={step.forEach ?? ''}
            onChange={(e) =>
              onChange({ ...step, forEach: e.target.value || undefined })
            }
          >
            <option value="">Run once</option>
            {earlier.map((c) => (
              <option key={c.ref} value={c.ref}>
                {c.label}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <Field
        label="Gives"
        info="Names later steps can read. Filled in from `civex output name=…` in the commands."
      >
        <NamesInput
          names={run.outputs}
          onChange={(outputs) =>
            onChange({ ...step, run: { ...run, outputs } })
          }
        />
      </Field>
    </div>
  )
}

/** Names as typed (so a separator can be typed); the step gets the names. */
function NamesInput({
  names,
  onChange,
}: {
  names: string[]
  onChange: (names: string[]) => void
}) {
  const [text, setText] = useState(names.join(', '))
  const [seen, setSeen] = useState(names)
  // Names added from outside (the commands, a run) show up in the text.
  if (names.join() !== seen.join()) {
    setSeen(names)
    setText(names.join(', '))
  }
  return (
    <Input
      size="sm"
      className="font-mono"
      value={text}
      placeholder="rows, total"
      onChange={(e) => {
        setText(e.target.value)
        const next = e.target.value.split(/[,\s]+/).filter((n) => n !== '')
        setSeen(next)
        onChange(next)
      }}
    />
  )
}
