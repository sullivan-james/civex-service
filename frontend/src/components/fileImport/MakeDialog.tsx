import { useState } from 'react'
import { displayLabel } from '../../utils/naming'
import { madeChoice } from './tree'
import { toKey } from './plan'
import { type Schema } from '../../api/schemas'
import { type Choice, type FolderItem } from '../../api/fileImports'
import { FormDialog, Options, SelectField, TextField } from '../ui'

const TYPES: Record<string, string> = {
  string: 'Text',
  integer: 'Whole number',
  float: 'Number',
  date: 'Date',
  datetime: 'Date and time',
}

/** A field that isn't there yet, or a kind each of the files is one of. */
export function MakeDialog({
  schemas,
  kinds,
  named,
  items,
  onClose,
  onMake,
}: {
  /** Every kind there is: a new one is called something else. */
  schemas: Schema[]
  /** The kinds a field can be made in; null: a kind is made. */
  kinds: Schema[] | null
  named: string[]
  items: FolderItem[]
  onClose: () => void
  onMake: (choice: Choice) => void
}) {
  const loose = items.every((i) => i.file)
  const [goes, setGoes] = useState<'field' | 'file'>(loose ? 'file' : 'field')
  // A record above has been named: only its files are still to come.
  const usable = (kinds ?? []).filter(
    (s) => goes === 'file' || !named.includes(s.name),
  )
  const [picked, setPicked] = useState('')
  const kind = usable.some((s) => s.name === picked)
    ? picked
    : (usable[0]?.name ?? '')
  const [name, setName] = useState('')
  const [dtype, setDtype] = useState('string')
  const reads = ['string', ...new Set(items.flatMap((i) => i.reads))]
  const key = toKey(name)
  const taken = kinds
    ? usable.find((s) => s.name === kind)?.fields.some((f) => f.name === key)
    : schemas.some((s) => s.name === key)
  return (
    <FormDialog
      title={kinds ? 'New field' : 'New kind'}
      size="sm"
      onClose={onClose}
      className="space-y-4"
      action={{
        label: 'Use it',
        disabled: !key || taken || (!!kinds && !kind),
        onClick: () =>
          onMake(madeChoice({ goes, kind: kinds ? kind : '', name, dtype })),
      }}
    >
      {kinds && !loose && (
        <SelectField
          label="It holds"
          value={goes}
          onValue={(v) => setGoes(v as 'field' | 'file')}
        >
          <option value="field">The folder&apos;s name</option>
          <option value="file">The files in it</option>
        </SelectField>
      )}
      {kinds && (
        <SelectField label="Of each" value={kind} onValue={setPicked}>
          <Options
            of={usable}
            by={(s) => [s.name, displayLabel(s.name, s.label)]}
          />
        </SelectField>
      )}
      <TextField
        label="Name"
        value={name}
        onValue={setName}
        error={
          taken
            ? `There is a ${kinds ? 'field' : 'kind'} called that.`
            : name.trim() && !key
              ? 'Use at least one letter from a to z, or a digit.'
              : undefined
        }
      />
      {kinds && goes === 'field' && reads.length > 1 && (
        <SelectField label="Read as" value={dtype} onValue={setDtype}>
          <Options of={reads} by={(t) => [t, TYPES[t] ?? t]} />
        </SelectField>
      )}
    </FormDialog>
  )
}
