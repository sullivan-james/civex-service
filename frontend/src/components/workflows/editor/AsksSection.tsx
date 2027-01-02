import { Plus, X } from 'lucide-react'
import { Button, Input } from '../../ui'
import type { StepInfo } from '../../../api/steps'
import { portNames } from '../../../utils/stepPorts'
import { slugify } from '../../../utils/naming'
import { TypedInput } from '../TypedInput'
import {
  renamePort,
  type DraftInput,
  type PortKind,
  type WorkflowDraft,
} from '../../../utils/workflowModel'

/** A default as written: a number where it reads as one, else the text. */
function asDefault(text: string): unknown {
  const t = text.trim()
  if (!t) return null
  return /^-?\d+(\.\d+)?$/.test(t) ? Number(t) : text
}

/** A key no other input has, from the label. */
function keyFor(label: string, taken: string[]): string {
  const base = slugify(label) || 'value'
  let key = base
  for (let n = 2; taken.includes(key); n++) key = `${base}_${n}`
  return key
}

const ADD: [PortKind, string][] = [
  ['value', 'A value'],
  ['files', 'Files'],
  ['table', 'A table'],
]

/** What a workflow asks for when someone starts it by hand: a label each, and
 * a value's default. Steps get one by its name, which follows the label. */
export function AsksSection({
  draft,
  infos,
  onChange,
}: {
  draft: WorkflowDraft
  infos: StepInfo[]
  onChange: (patch: Partial<WorkflowDraft>) => void
}) {
  const others = (key: string) =>
    portNames(draft.steps, draft.inputs, infos).filter((k) => k !== key)

  const change = (key: string, patch: Partial<DraftInput>) => {
    let to = key
    if (patch.label !== undefined) to = keyFor(patch.label, others(key))
    const inputs = draft.inputs.map((i) =>
      i.key === key ? { ...i, ...patch, key: to } : i,
    )
    if (to === key) return onChange({ inputs })
    const steps = renamePort(draft.steps, key, to)
    onChange({ inputs, steps })
  }

  return (
    <div className="space-y-2">
      {draft.inputs.map((v, n) => (
        // By place, not key: the key follows the label as it is typed.
        <div key={n} className="flex flex-wrap items-center gap-2">
          <Input
            size="sm"
            aria-label={`Name of the ${v.type}`}
            placeholder={v.type === 'value' ? 'Threshold' : 'Recordings'}
            value={v.label}
            onValue={(text) => change(v.key, { label: text })}
          />
          {v.type === 'value' ? (
            <>
              <span className="text-xs text-fg-muted">default</span>
              <TypedInput
                size="sm"
                aria-label={`Default for ${v.label || v.key}`}
                className="w-28"
                value={v.default}
                toText={(d) => (d == null ? '' : String(d))}
                read={asDefault}
                onRead={(d) => change(v.key, { default: d })}
              />
            </>
          ) : (
            <span className="text-xs text-fg-muted">{v.type}</span>
          )}
          <Button
            size="sm"
            variant="ghost"
            aria-label={`Remove ${v.label || v.key}`}
            onClick={() =>
              onChange({ inputs: draft.inputs.filter((i) => i.key !== v.key) })
            }
          >
            <X size={14} aria-hidden />
          </Button>
        </div>
      ))}
      <p className="flex flex-wrap items-center gap-1 text-sm">
        <span className="text-fg-muted">Ask for</span>
        {ADD.map(([type, label]) => (
          <Button
            key={type}
            size="sm"
            variant="ghost"
            onClick={() =>
              onChange({
                inputs: [
                  ...draft.inputs,
                  {
                    key: keyFor(type, others('')),
                    type,
                    label: '',
                    ...(type === 'value' ? { default: null } : {}),
                  },
                ],
              })
            }
          >
            <Plus size={14} aria-hidden /> {label}
          </Button>
        ))}
      </p>
    </div>
  )
}
