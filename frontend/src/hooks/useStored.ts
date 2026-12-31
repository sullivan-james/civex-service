import { useCallback, useState } from 'react'
import { projectKey } from '../utils/host'
import { keep, keptJson } from '../utils/kept'

/** Read such a choice once, outside a component (a flow that runs later). */
export function readStored<T>(key: string, initial: T): T {
  return keptJson(projectKey(key), initial)
}

/** A small choice kept in this browser for this project (a panel's width,
 * whether it is folded): read once, written on every change. */
export function useStored<T>(key: string, initial: T): [T, (next: T) => void] {
  const [value, setValue] = useState<T>(() => readStored(key, initial))
  const name = projectKey(key)
  const set = useCallback(
    (next: T) => {
      setValue(next)
      keep(name, JSON.stringify(next))
    },
    [name],
  )
  return [value, set]
}
