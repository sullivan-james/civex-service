import { useState } from 'react'
import type { StepFolder, StepOption } from '../../../api/workflows'
import { CheckRow, Field, Input, type InputProps, Select } from '../../ui'

/** The value an option shows: what is set, else its default. */
function shown(opt: StepOption, given: Record<string, unknown>): unknown {
  return opt.name in given ? given[opt.name] : opt.default
}

/** A number typed as text: what is half typed ("0.") or emptied stays on
 * screen, while the step gets the number (or nothing, which shows the
 * default again once the box is left). */
function NumberInput({
  value,
  integer,
  onChange,
  ...rest
}: {
  value: unknown
  integer: boolean
  onChange: (value: unknown) => void
} & Omit<InputProps, 'value' | 'onChange' | 'size'>) {
  const [typed, setTyped] = useState<string | null>(null)
  return (
    <Input
      {...rest}
      size="sm"
      type="number"
      step={integer ? 1 : 'any'}
      value={typed ?? (value == null ? '' : String(value))}
      onChange={(e) => {
        const raw = e.target.value
        setTyped(raw)
        onChange(
          raw === '' || Number.isNaN(Number(raw)) ? undefined : Number(raw),
        )
      }}
      onBlur={() => setTyped(null)}
    />
  )
}

function OptionControl({
  opt,
  value,
  onChange,
}: {
  opt: StepOption
  value: unknown
  onChange: (value: unknown) => void
}) {
  if (opt.type === 'boolean') {
    return (
      <CheckRow
        compact
        title={opt.label}
        description={opt.description ?? undefined}
        checked={value === true}
        onChange={(on) => onChange(on)}
      />
    )
  }
  return (
    <Field
      label={opt.label}
      info={opt.description ?? undefined}
      required={opt.required && opt.default == null}
    >
      {opt.type === 'choice' ? (
        <Select
          size="sm"
          value={value == null ? '' : String(value)}
          onChange={(e) => {
            const picked = opt.choices.find((c) => String(c) === e.target.value)
            onChange(picked)
          }}
        >
          {value == null && <option value="">—</option>}
          {opt.choices.map((c) => (
            <option key={String(c)} value={String(c)}>
              {String(c)}
            </option>
          ))}
        </Select>
      ) : opt.type === 'string' ? (
        <Input
          size="sm"
          value={value == null ? '' : String(value)}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <NumberInput
          integer={opt.type === 'integer'}
          value={value}
          onChange={onChange}
        />
      )}
    </Field>
  )
}

/** The options of a reusable step (`step.yaml`) as a form: label, an input of
 * the option's type, its default shown until changed. Changing one writes it
 * to the step's `with:`. */
export function StepFolderFields({
  folder,
  values,
  onChange,
}: {
  folder: StepFolder
  values: Record<string, unknown>
  onChange: (values: Record<string, unknown>) => void
}) {
  return (
    <>
      {folder.options.map((opt) => (
        <OptionControl
          key={opt.name}
          opt={opt}
          value={shown(opt, values)}
          onChange={(v) => {
            const next = { ...values }
            if (v === undefined) delete next[opt.name]
            else next[opt.name] = v
            onChange(next)
          }}
        />
      ))}
    </>
  )
}
