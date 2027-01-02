import { describe, expect, it } from 'vitest'
import { ApiError } from './api/client'
import { createQueryClient } from './queryClient'

describe('the app’s query client', () => {
  const { queries, mutations } = createQueryClient().getDefaultOptions()
  const retry = queries!.retry as (count: number, error: Error) => boolean

  // civex on this computer answers with no network at all; react-query's own
  // default would hold every request until the browser is online again.
  it('asks and saves although the browser says it is offline', () => {
    expect(queries!.networkMode).toBe('always')
    expect(mutations!.networkMode).toBe('always')
    expect(queries!.refetchOnReconnect).toBe(true)
  })

  it('asks again after a failure that may pass, not after a refusal', () => {
    expect(retry(0, new ApiError('no', 404))).toBe(false)
    expect(retry(0, new ApiError('wait', 429))).toBe(true)
    expect(retry(0, new ApiError('down', 503))).toBe(true)
    expect(retry(3, new ApiError('down', 503))).toBe(false)
  })
})
