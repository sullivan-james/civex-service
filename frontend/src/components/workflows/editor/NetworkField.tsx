import { useState } from 'react'
import { Field, Input } from '../../ui'

/** The addresses a workflow may reach, typed as text (spaces or commas
 * between) and kept as a list. */
export function NetworkField({
  hosts,
  error,
  onChange,
}: {
  hosts: string[]
  error?: string
  onChange: (hosts: string[]) => void
}) {
  const [text, setText] = useState(hosts.join(', '))
  return (
    <Field label="Addresses it may reach" error={error}>
      <Input
        size="sm"
        className="font-mono"
        value={text}
        placeholder="pypi.org, files.pythonhosted.org"
        onChange={(e) => {
          setText(e.target.value)
          onChange(e.target.value.split(/[\s,]+/).filter((h) => h !== ''))
        }}
      />
    </Field>
  )
}
