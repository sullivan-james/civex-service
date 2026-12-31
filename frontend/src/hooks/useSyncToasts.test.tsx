import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import { useManualSync } from './useSyncToasts'

const { mutate, toast, status } = vi.hoisted(() => ({
  mutate: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
  status: {
    data: { configured: true, last_synced_at: null, last_error_at: null },
  },
}))

vi.mock('./useRemote', () => ({
  useRemoteStatus: () => status,
  useSyncNow: () => ({ mutate, isPending: false }),
}))
vi.mock('../components/ui/ToastProvider', () => ({ useToast: () => toast }))

beforeEach(() => {
  mutate.mockReset()
  toast.error.mockReset()
})

describe('useManualSync', () => {
  it('stops spinning and says why when the request is refused', () => {
    const { result } = renderHook(() => useManualSync())
    act(() => result.current.request())
    expect(result.current.spinning).toBe(true)

    act(() =>
      mutate.mock.calls[0][1].onError(
        new ApiError('This project is not following an authority', 400),
      ),
    )

    expect(result.current.spinning).toBe(false)
    expect(toast.error).toHaveBeenCalledWith(
      'This project is not following an authority',
    )
  })
})
