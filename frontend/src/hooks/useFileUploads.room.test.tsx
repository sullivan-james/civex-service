import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { useFileUploads } from './useFileUploads'
import { filesApi } from '../api/files'
import { resetUploads, useUploads } from '../uploads/uploadStore'

vi.mock('../api/files', async (original) => ({
  ...(await original<typeof import('../api/files')>()),
  filesApi: { uploadBatch: vi.fn(), room: vi.fn() },
}))

const upload = vi.mocked(filesApi.uploadBatch)
const room = vi.mocked(filesApi.room)
const file = (name: string, size: number) =>
  new File([new Uint8Array(size)], name)

beforeEach(() => {
  upload.mockReset()
  room.mockReset()
  resetUploads()
})

describe('files that do not fit the plan', () => {
  it('are refused before anything is sent; the rest go up', async () => {
    room.mockResolvedValue(1000)
    upload.mockImplementation(async (files) => ({
      files: files.map((f) => ({
        volume: 'v',
        sha256: f.name,
        filename: f.name,
        size: f.size,
      })),
      stopped: null,
    }))
    const { result } = renderHook(() => ({
      up: useFileUploads(),
      list: useUploads(),
    }))
    let outcome!: Awaited<ReturnType<typeof result.current.up.run>>
    await act(async () => {
      outcome = await result.current.up.run([
        file('small', 400),
        file('huge', 5000),
        file('also', 500),
      ])
    })
    expect(upload).toHaveBeenCalledTimes(1)
    expect(upload.mock.calls[0][0].map((f) => f.name)).toEqual([
      'small',
      'also',
    ])
    expect(outcome.refs.map((r) => r.filename)).toEqual(['small', 'also'])
    expect(
      result.current.list.items.map((i) => [i.name, i.status, i.error]),
    ).toEqual([
      ['small', 'done', undefined],
      ['huge', 'failed', 'Does not fit: 600 B of room left'],
      ['also', 'done', undefined],
    ])
  })

  it('a host with no limit, or no answer, refuses nothing', async () => {
    room.mockResolvedValue(null)
    upload.mockResolvedValue({ files: [], stopped: null })
    const { result } = renderHook(() => useFileUploads())
    await act(async () => {
      await result.current.run([file('x', 10_000_000)])
    })
    expect(upload).toHaveBeenCalledTimes(1)
  })
})
