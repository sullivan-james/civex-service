

/** A `file_list` value as the list it is meant to be. A lone file (written
 * before the server refused that shape) is a list of one, and anything that
 * isn't a list is none, so a page showing the field never fails on it. */
export function fileListOf<T = unknown>(value: unknown): T[] {
  if (Array.isArray(value)) return value as T[]
  if (value && typeof value === 'object') return [value as T]
  return []
}
