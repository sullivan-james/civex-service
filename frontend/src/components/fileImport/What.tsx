import { type Choice } from '../../api/fileImports'
import { Select } from '../ui'
import { NEW_FIELD, NEW_KIND } from './labels'
import { valueOf, type Option } from './tree'

const DIFFERENT = 'different'

/** The one menu: what a folder, or its files, are. */
export function What({
  label,
  choice,
  different = false,
  none = 'Choose…',
  options,
  kinds,
  onChoice,
  onMake,
}: {
  label: string
  choice: Choice | undefined
  different?: boolean
  none?: string
  options: Option[]
  /** A new kind can be made here. */
  kinds: boolean
  onChoice: (choice: Choice | null) => void
  onMake: (value: string) => void
}) {
  const heads = [...new Set(options.map((o) => o.head))]
  const value = valueOf(choice)
  const unsaid = !choice && !different && none === 'Choose…'
  return (
    <Select
      size="sm"
      aria-label={label}
      className={`w-full min-w-0 ${unsaid ? 'border-attention-muted! bg-attention-subtle!' : ''}`}
      value={different ? DIFFERENT : value}
      onValue={(v) => {
        if (v === NEW_FIELD || v === NEW_KIND) onMake(v)
        else
          onChoice(options.find((o) => valueOf(o.choice) === v)?.choice ?? null)
      }}
    >
      {different && (
        <option value={DIFFERENT} disabled>
          Different
        </option>
      )}
      <option value="">{none}</option>
      {heads.map((head) => (
        <optgroup key={head} label={head}>
          {options
            .filter((o) => o.head === head)
            .map((o) => (
              <option
                key={valueOf(o.choice)}
                value={valueOf(o.choice)}
                disabled={o.off && valueOf(o.choice) !== value}
              >
                {o.label}
              </option>
            ))}
        </optgroup>
      ))}
      <optgroup label="Not there yet">
        <option value={NEW_FIELD}>New field…</option>
        {kinds && (
          <option value={NEW_KIND}>New kind, one for each file…</option>
        )}
      </optgroup>
    </Select>
  )
}
