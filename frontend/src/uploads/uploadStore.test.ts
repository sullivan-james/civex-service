import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  canRetry,
  clearFinished,
  resetUploads,
  retryFailed,
  startUpload,
  stopAll,
} from './uploadStore'
import { renderHook } from '@testing-library/react'
import { useUploads } from './uploadStore'

const file = (name: string, size: number) =>
  new File([new Uint8Array(size)], name)

let now = 0
beforeEach(() => {
  now = 0
  resetUploads(() => now)
})

const snap = () => renderHook(() => useUploads()).result.current

describe('the one list of uploads', () => {
  it('lists every file queued, then follows the request in flight', () => {
    const t = startUpload([file('a', 100), file('b', 300)], () => {})
    expect(snap().items.map((i) => i.status)).toEqual(['queued', 'queued'])
    t.progress([0, 1], 150, false)
    const s = snap()
    expect(s.items.map((i) => [i.loaded, i.status])).toEqual([
      [100, 'uploading'],
      [50, 'uploading'],
    ])
    expect(s.size).toBe(400)
    expect(s.loaded).toBe(150)
    t.progress([0, 1], 400, true)
    expect(snap().items.map((i) => i.status)).toEqual(['saving', 'saving'])
    t.done([0, 1])
    expect(snap().active).toBe(0)
    expect(snap().done).toBe(2)
  })

  it('works out speed and time left over the last few seconds', () => {
    const t = startUpload([file('a', 10_000)], () => {})
    t.progress([0], 0, false)
    now = 2000
    t.progress([0], 4000, false)
    const s = snap()
    expect(s.rate).toBeCloseTo(2000, 0)
    expect(s.eta).toBeCloseTo(3, 0)
  })

  it('a stop fails the file and the ones after it, and says which', () => {
    const t = startUpload([file('a', 1), file('b', 1), file('c', 1)], () => {})
    t.done([0])
    t.stop([1, 2], 'No space left')
    expect(snap().items.map((i) => [i.status, i.error])).toEqual([
      ['done', undefined],
      ['failed', 'No space left'],
      ['failed', 'Not added'],
    ])
  })

  it('a file refused before it is sent is never retried', () => {
    const retry = vi.fn()
    const t = startUpload([file('a', 1), file('b', 1)], () => {}, retry)
    t.refuse(1, 'Does not fit: 0 B of room left')
    t.stop([0], 'boom')
    const [a, b] = snap().items
    expect(canRetry(a)).toBe(true)
    expect(canRetry(b)).toBe(false)
    retryFailed(a.batch)
    expect(retry).toHaveBeenCalledTimes(1)
    expect(retry.mock.calls[0][0].map((f: File) => f.name)).toEqual(['a'])
    expect(snap().items.map((i) => i.name)).toEqual(['b'])
  })

  it('cannot retry once the form that started the files is gone', () => {
    const t = startUpload([file('a', 1)], () => {}, vi.fn())
    t.stop([0], 'x')
    t.detach()
    expect(canRetry(snap().items[0])).toBe(false)
  })

  it('stopAll stops every batch that is still going, and clearing keeps those', () => {
    const a = vi.fn()
    const b = vi.fn()
    const one = startUpload([file('a', 1)], a)
    startUpload([file('b', 1)], b)
    one.done([0])
    stopAll()
    expect(a).not.toHaveBeenCalled()
    expect(b).toHaveBeenCalled()
    clearFinished()
    expect(snap().items.map((i) => i.name)).toEqual(['b'])
  })
})
