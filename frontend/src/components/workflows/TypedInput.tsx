import { useState } from 'react'
import { Input, type InputProps } from '../ui'

/** An input for a value kept as something other than the text typed: a number,
 * a list. What is typed stays as typed ("0.0" on the way to "0.05", "a, " on
 * the way to "a, b") while the value read from it is passed on; a change from
 * elsewhere (Discard, another step) replaces it. */
export function TypedInput<T>({
  value,
  toText,
  read,
  onRead,
  ...props
}: Omit<InputProps, 'value' | 'onChange' | 'onValue'> & {
  value: T
  toText: (value: T) => string
  read: (text: string) => T
  onRead: (value: T) => void
}) {
  const key = toText(value)
  const [typed, setTyped] = useState({ text: key, key })
  if (typed.key !== key) setTyped({ text: key, key })
  return (
    <Input
      {...props}
      value={typed.text}
      onValue={(text) => {
        const next = read(text)
        setTyped({ text, key: toText(next) })
        onRead(next)
      }}
    />
  )
}
