/** True for the values the record form treats as "not set" -- omitted from
 * payloads rather than sent as empty strings/nulls. An empty list counts as
 * empty too (a cleared `file_list` / `reference_list` / `tags`). */
export function isEmptyValue(value: unknown): boolean {
  return (
    value === '' ||
    value === undefined ||
    value === null ||
    (Array.isArray(value) && value.length === 0)
  )
}

/** A `file_list` value as the list it is meant to be. A lone file (written
 * before the server refused that shape) is a list of one, and anything that
 * isn't a list is none, so a page showing the field never fails on it. */
export function fileListOf<T = unknown>(value: unknown): T[] {
  if (Array.isArray(value)) return value as T[]
  if (value && typeof value === 'object') return [value as T]
  return []
}
