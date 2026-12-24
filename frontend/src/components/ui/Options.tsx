import type { ReactNode } from 'react'

type Value = string | number

/** The `<option>`s of a Select: a list of words, of `{ value, label }`, or of
 * anything else with `by` giving each one's value and label. */
export function Options<T>({
  of,
  by = plain,
}: {
  of: readonly T[] | null | undefined
  by?: (item: T, i: number) => readonly [Value, ReactNode]
}) {
  return of?.map((item, i) => {
    const [value, label] = by(item, i)
    return (
      <option key={value} value={value}>
        {label}
      </option>
    )
  })
}

function plain(item: unknown): readonly [Value, ReactNode] {
  if (typeof item !== 'object' || item === null)
    return [item as Value, item as Value]
  const { value, label } = item as { value: Value; label: ReactNode }
  return [value, label]
}
