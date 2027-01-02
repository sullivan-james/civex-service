import { ApiError } from '../api/client'

/** What was asked for is gone, or not this person's to see: nothing kept on
 * screen stands for it, and asking again won't help. */
export const isGone = (e: unknown) =>
  e instanceof ApiError && (e.status === 404 || e.status === 403)

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (e instanceof Error) return e.message
  return 'Something went wrong.'
}
