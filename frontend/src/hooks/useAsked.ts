import {
  keepPreviousData,
  useQuery,
  type QueryKey,
  type UseQueryOptions,
} from '@tanstack/react-query'

/** What the server says `about` something, once it is known what: nothing is
 * asked while that is null, undefined or empty. Kept under `key` and it. */
export function useAsked<A, R>(
  key: QueryKey,
  about: A | null | undefined,
  ask: (about: A) => Promise<R>,
  options: Omit<UseQueryOptions<R>, 'queryKey' | 'queryFn'> = {},
) {
  const known = about !== null && about !== undefined && about !== ''
  return useQuery({
    queryKey: [...key, about],
    queryFn: () => ask(about as A),
    ...options,
    enabled: known && options.enabled !== false,
  })
}

/** For a question asked again as its answer is on screen: the last answer
 * stays until the next is here. */
export const KEEP = { placeholderData: keepPreviousData }
