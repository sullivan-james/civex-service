import { Plus, X } from 'lucide-react'
import { Button, Input } from '../../ui'
import { slugify } from '../../../utils/naming'
import {
  INPUT_SOURCE,
  type DraftInput,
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

/** The values a workflow asks for when someone starts it by hand: a label and
 * a default each. Steps read one as `__input__.<key>`; the key follows the
 * label, and the steps that read it follow the key. */
export function AsksSection({
  draft,
  onChange,
}: {
  draft: WorkflowDraft
  onChange: (patch: Partial<WorkflowDraft>) => void
}) {
  const values = draft.inputs.filter((i) => i.type === 'value')
  // Files a step asks for are given under the step's id, in the same place.
  const others = (key: string) => [
    ...draft.inputs.map((i) => i.key).filter((k) => k !== key),
    ...draft.steps.map((s) => s.id),
  ]

  const change = (key: string, patch: Partial<DraftInput>) => {
    let to = key
    if (patch.label !== undefined) to = keyFor(patch.label, others(key))
    const inputs = draft.inputs.map((i) =>
      i.key === key ? { ...i, ...patch, key: to } : i,
    )
    if (to === key) return onChange({ inputs })
    const from = `${INPUT_SOURCE}.${key}`
    const steps = draft.steps.map((s) => ({
      ...s,
      inputs: Object.fromEntries(
        Object.entries(s.inputs).map(([k, v]) => [
          k,
          v === from ? `${INPUT_SOURCE}.${to}` : v,
        ]),
      ),
    }))
    onChange({ inputs, steps })
  }

  return (
    <div className="space-y-2">
      {values.map((v, n) => (
        // By place, not key: the key follows the label as it is typed.
        <div key={n} className="flex items-center gap-2">
          <Input
            size="sm"
            aria-label="Value"
            placeholder="Threshold"
            value={v.label}
            onChange={(e) => change(v.key, { label: e.target.value })}
          />
          <span className="text-xs text-fg-muted">default</span>
          <Input
            size="sm"
            aria-label={`Default for ${v.label || v.key}`}
            className="w-28"
            value={v.default == null ? '' : String(v.default)}
            onChange={(e) =>
              change(v.key, { default: asDefault(e.target.value) })
            }
          />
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
      <Button
        size="sm"
        variant="ghost"
        onClick={() =>
          onChange({
            inputs: [
              ...draft.inputs,
              {
                key: keyFor('value', others('')),
                type: 'value',
                label: '',
                default: null,
              },
            ],
          })
        }
      >
        <Plus size={14} aria-hidden /> A value to ask for when it’s started by
        hand
      </Button>
    </div>
  )
}
