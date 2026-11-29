import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, renderHook, screen, waitFor } from '@testing-library/react'
import { fileAccessApi } from '../api/fileAccess'
import { StagingProgress } from '../components/ui/StagingProgress'
import { useProgressId, useProgressWatch } from './useStagingProgress'

vi.mock('../api/fileAccess', async (original) => ({
  ...(await original<typeof import('../api/fileAccess')>()),
  fileAccessApi: { progress: vi.fn() },
}))

const ask = vi.mocked(fileAccessApi.progress)
const state = (done: number, total: number, phase = 'Counting') => ({
  phase,
  done,
  total,
  finished: false,
  error: null,
})

beforeEach(() => ask.mockReset())
afterEach(() => vi.useRealTimers())

describe('useProgressId', () => {
  it('keeps the id while the key holds and changes it with the key', () => {
    const { result, rerender } = renderHook(({ k }) => useProgressId(k), {
      initialProps: { k: 'a' },
    })
    const first = result.current
    rerender({ k: 'a' })
    expect(result.current).toBe(first)
    rerender({ k: 'b' })
    expect(result.current).not.toBe(first)
  })
})

describe('useProgressWatch', () => {
  it('reports what the server says while active, and nothing before it began', async () => {
    ask.mockRejectedValueOnce(new Error('404')).mockResolvedValue(state(3, 10))
    const { result } = renderHook(() => useProgressWatch('id-1', true, 10))
    expect(result.current).toBeNull()
    await waitFor(() => expect(result.current?.done).toBe(3))
    expect(ask).toHaveBeenCalledWith('id-1')
  })

  it('does not ask while inactive', async () => {
    renderHook(() => useProgressWatch('id-2', false, 10))
    await new Promise((r) => setTimeout(r, 50))
    expect(ask).not.toHaveBeenCalled()
  })
})

describe('StagingProgress', () => {
  it('shows a count out of a known total', () => {
    render(<StagingProgress progress={state(25, 100, 'Reading the records')} />)
    expect(screen.getByText('25 of 100')).toBeTruthy()
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe(
      '25',
    )
  })

  it('is a running count on a pulsing bar when the total is unknown', () => {
    render(<StagingProgress progress={state(1200, 0)} />)
    expect(screen.getByText('1,200')).toBeTruthy()
    expect(
      screen.getByRole('progressbar').getAttribute('aria-valuenow'),
    ).toBeNull()
  })

  it('says it is working before the server has begun', () => {
    render(<StagingProgress progress={null} />)
    expect(screen.getByText('Working it out…')).toBeTruthy()
  })
})
