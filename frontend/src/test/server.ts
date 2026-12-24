import { vi } from 'vitest'

/** An answer as the server gives it. */
export const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

/** Stand in for the server: `answer` is what each request gets. */
export function onFetch(
  answer: (url: URL, init?: RequestInit) => Promise<Response> | Response,
) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    answer(new URL(String(input), 'http://x'), init),
  )
  vi.stubGlobal('fetch', fetch)
  return fetch
}
