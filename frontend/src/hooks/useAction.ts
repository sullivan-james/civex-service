import {
  useMutation,
  useQueryClient,
  type QueryClient,
  type QueryKey,
} from '@tanstack/react-query'
import { useToast, type ToastOptions } from '../components/ui/ToastProvider'
import { errorMessage } from '../lib/errors'

/** Queries by the start of their key; a one-word key as itself. `[]` is every
 * query there is. */
export type Keys = readonly (string | QueryKey)[]

export const refreshKeys = (qc: QueryClient, keys: Keys) =>
  Promise.all(
    keys.map((key) =>
      qc.invalidateQueries({ queryKey: typeof key === 'string' ? [key] : key }),
    ),
  )

interface ActionOptions<V, R> {
  /** Asked again once it is done. */
  stale?: Keys
  /** The same, and the action isn't over until they have been. */
  reload?: Keys
  /** Asked again when it fails (part of it may have been done). */
  staleOnError?: Keys
  /** `stale` and `reload` hold when it fails too. */
  always?: boolean
  /** The query its answer is the new value of. */
  answers?: QueryKey
  done?: (result: R, vars: V) => void
  failed?: (error: Error) => void
}

/** Something a person does that changes what is stored, and which queries it
 * changes the answer to. */
export function useAction<R, V = void>(
  fn: (vars: V) => Promise<R>,
  options: ActionOptions<V, R> = {},
) {
  const qc = useQueryClient()
  const { stale = [], reload, staleOnError, always, answers } = options
  const refresh = () => {
    void refreshKeys(qc, stale)
    return reload && refreshKeys(qc, reload)
  }
  return useMutation<R, Error, V>({
    // Only what it was called with: react-query passes more, which `fn` would
    // take for its own optional arguments.
    mutationFn: (vars) => fn(vars),
    onSuccess: (result, vars) => {
      if (answers) qc.setQueryData(answers, result)
      options.done?.(result, vars)
      return always ? undefined : refresh()
    },
    onError: (error) => {
      if (staleOnError) void refreshKeys(qc, staleOnError)
      options.failed?.(error)
    },
    onSettled: always ? refresh : undefined,
  })
}

/** An action that says what it did in a toast, and with `toastErrors` why it
 * could not (else whoever asked shows that). */
export function useToldAction<R, V = void>(
  fn: (vars: V) => Promise<R>,
  {
    said,
    toastErrors,
    ...options
  }: ActionOptions<V, R> & {
    said: string | ((result: R, vars: V) => string | [string, ToastOptions])
    toastErrors?: boolean
  },
) {
  const toast = useToast()
  return useAction(fn, {
    ...options,
    done: (result, vars) => {
      const say = typeof said === 'string' ? said : said(result, vars)
      if (typeof say === 'string') toast.success(say)
      else toast.success(...say)
      options.done?.(result, vars)
    },
    failed: toastErrors
      ? (error) => toast.error(errorMessage(error))
      : undefined,
  })
}

/** The Undo button of an action's toast (none without an `undo`). */
export function useUndo(stale: Keys) {
  const qc = useQueryClient()
  const toast = useToast()
  return (undo: (() => Promise<unknown>) | undefined, said: string) => ({
    action: undo && {
      label: 'Undo',
      onClick: () => {
        undo().then(
          () => {
            void refreshKeys(qc, stale)
            toast.success(said)
          },
          (error) => toast.error(errorMessage(error)),
        )
      },
    },
  })
}
