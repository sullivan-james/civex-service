import { useState } from 'react'
import { Field, Input, Select } from '../../ui'
import {
  ENVIRONMENTS,
  environmentOf,
} from '../../../utils/workflowEnvironments'

/** Where commands run: one of the listed environments, or an image of your
 * own. `none` is what the empty choice says (the workflow's, or this
 * computer). */
export function EnvironmentSelect({
  value,
  onChange,
  none,
  label = 'Environment',
  error,
}: {
  value: string
  onChange: (image: string) => void
  none: string
  label?: string
  error?: string
}) {
  const listed = environmentOf(value)
  const [own, setOwn] = useState(value !== '' && !listed)
  const selected = own ? 'own' : listed ? listed.id : ''
  return (
    <div className="space-y-2">
      <Field label={label} error={own ? undefined : error}>
        <Select
          size="sm"
          value={selected}
          onChange={(e) => {
            const v = e.target.value
            setOwn(v === 'own')
            if (v === 'own') onChange(listed ? '' : value)
            else onChange(ENVIRONMENTS.find((x) => x.id === v)?.image ?? '')
          }}
        >
          <option value="">{none}</option>
          {ENVIRONMENTS.map((e) => (
            <option key={e.id} value={e.id}>
              {e.label}
            </option>
          ))}
          <option value="own">My own image…</option>
        </Select>
      </Field>
      {own && (
        <Field label="Image" error={error}>
          <Input
            size="sm"
            className="font-mono"
            value={value}
            placeholder="python:3.12-slim"
            onChange={(e) => onChange(e.target.value.trim())}
          />
        </Field>
      )}
    </div>
  )
}
