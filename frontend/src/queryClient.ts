import { QueryClient } from '@tanstack/react-query'
import { ApiError } from './api/client'

/** The query client the app runs on (`main.tsx`, and `embed.tsx` when mounted). */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // Asked even when the browser says it is offline: civex is often on
        // this same machine, and react-query would otherwise hold every
        // request (an endless "Loading") until the network is back. A request
        // that can't get through fails and says so.
        networkMode: 'always',
        refetchOnReconnect: true,
        staleTime: 30_000,
        // A 4xx (not found, bad request, ...) means the request itself is
        // wrong, not a transient failure -- retrying it unchanged just burns
        // ~7s of backoff (react-query's default 3 retries) before a "not
        // found" page can even render. Keep the default retry count for
        // everything else (network blips, 5xx, being asked to wait).
        retry: (failureCount, error) =>
          error instanceof ApiError &&
          error.status >= 400 &&
          error.status < 500 &&
          error.status !== 408 &&
          error.status !== 429
            ? false
            : failureCount < 3,
      },
      mutations: { networkMode: 'always' },
    },
  })
}
