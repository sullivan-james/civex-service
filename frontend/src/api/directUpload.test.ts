import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from './client'
import {
  DIRECT_MIN_BYTES,
  PARTS_IN_FLIGHT,
  planParts,
  resetDirectForTests,
  sendDirect,
  sha256Of,
  type UploadTarget,
} from './directUpload'
import { UploadConnectionError } from './files'
import { uploadPlan } from '../hooks/useFileUploads'

const target = (size: number, partSize: number): UploadTarget => ({
  part_size: partSize,
  parts: Array.from({ length: Math.ceil(size / partSize) }, (_, i) => ({
    number: i + 1,
    url: `https://bucket.test/part/${i + 1}`,
  })),
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  ticket: 't1',
})

async function webCryptoHex(data: Uint8Array<ArrayBuffer>): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', data)
  return [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('')
}

describe('planParts', () => {
  it('cuts the file as the server asked, the last part shorter', () => {
    const parts = planParts(10, target(10, 4))
    expect(parts.map((p) => [p.number, p.start, p.end])).toEqual([
      [1, 0, 4],
      [2, 4, 8],
      [3, 8, 10],
    ])
  })
})

describe('sha256Of', () => {
  it('hashes a file a chunk at a time, the same as all at once', async () => {
    expect(await sha256Of(new Blob(['abc']))).toBe(
      'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
    )
    const data = new Uint8Array(100_003).map((_, i) => (i * 31) % 251)
    expect(await sha256Of(new Blob([data]), undefined, 4096)).toBe(
      await webCryptoHex(data),
    )
  })
})

describe('uploadPlan', () => {
  it('sends big files alone and straight, the rest in batches, in order', () => {
    const big = new File([new Uint8Array(DIRECT_MIN_BYTES)], 'big.wav')
    const a = new File(['a'], 'a')
    const b = new File(['b'], 'b')
    expect(
      uploadPlan([a, big, b], true).map((p) => [
        p.files.map((f) => f.name),
        p.direct,
      ]),
    ).toEqual([
      [['a'], false],
      [['big.wav'], true],
      [['b'], false],
    ])
    expect(uploadPlan([a, big, b], false)).toEqual([
      { files: [a, big, b], direct: false },
    ])
  })
})

/** A stand-in for the browser's XMLHttpRequest that answers part PUTs. */
class FakeXhr {
  static open = 0
  static most = 0
  static failNext = 0
  static okBeforeFailing = Infinity
  static sent: number[] = []
  url = ''
  status = 0
  upload: { onprogress?: (e: { loaded: number }) => void } = {}
  onload?: () => void
  onerror?: () => void
  onabort?: () => void
  open(_method: string, url: string) {
    this.url = url
  }
  getResponseHeader(name: string) {
    return name === 'ETag' ? `"etag-${this.url.split('/').pop()}"` : null
  }
  aborted = false
  abort() {
    this.aborted = true
    this.onabort?.()
  }
  send(body: Blob) {
    FakeXhr.open++
    FakeXhr.most = Math.max(FakeXhr.most, FakeXhr.open)
    setTimeout(() => {
      FakeXhr.open--
      if (this.aborted) return
      if (
        FakeXhr.failNext > 0 ||
        FakeXhr.sent.length >= FakeXhr.okBeforeFailing
      ) {
        if (FakeXhr.failNext > 0) FakeXhr.failNext--
        this.onerror?.()
        return
      }
      this.upload.onprogress?.({ loaded: body.size })
      FakeXhr.sent.push(Number(this.url.split('/').pop()))
      this.status = 200
      this.onload?.()
    }, 1)
  }
}

describe('sendDirect', () => {
  const size = 20 * 1024
  const data = new Uint8Array(size).map((_, i) => i % 256)
  const file = new File([data], 'big.bin', { lastModified: 1 })
  let post: ReturnType<typeof vi.fn>
  let spy: { mockRestore: () => void }

  beforeEach(() => {
    resetDirectForTests()
    FakeXhr.open = FakeXhr.most = FakeXhr.failNext = 0
    FakeXhr.okBeforeFailing = Infinity
    FakeXhr.sent = []
    vi.stubGlobal('XMLHttpRequest', FakeXhr)
    post = vi.fn(async (path: string, body?: unknown) => {
      if (path === '/files/uploads') return target(size, 1024)
      if (path === '/files/uploads/complete') {
        const b = body as { sha256: string; parts: { number: number }[] }
        return {
          sha256: b.sha256,
          filename: 'big.bin',
          size,
          volume: 's3',
          parts: b.parts.length,
        }
      }
      return undefined
    })
    spy = vi.spyOn(api, 'post').mockImplementation(post as never)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    spy.mockRestore()
  })

  it('sends the parts several at once, then finishes with the hash', async () => {
    const seen: number[] = []
    const ref = await sendDirect(
      file,
      (info) => seen.push(info.loaded),
      new AbortController().signal,
    )
    expect(ref.sha256).toBe(await webCryptoHex(data))
    expect(FakeXhr.most).toBeGreaterThan(1)
    expect(FakeXhr.most).toBeLessThanOrEqual(PARTS_IN_FLIGHT)
    expect([...FakeXhr.sent].sort((x, y) => x - y)).toEqual(
      Array.from({ length: 20 }, (_, i) => i + 1),
    )
    expect(seen[seen.length - 1]).toBe(size)
  })

  it('tries a part again, and carries on from where a dropped connection stopped', async () => {
    FakeXhr.failNext = 1 // one failure: tried again, nobody notices
    await sendDirect(file, () => undefined, new AbortController().signal)
    expect(FakeXhr.sent).toHaveLength(20)

    resetDirectForTests()
    FakeXhr.sent = []
    FakeXhr.okBeforeFailing = 5 // then the connection is gone
    await expect(
      sendDirect(file, () => undefined, new AbortController().signal),
    ).rejects.toBeInstanceOf(UploadConnectionError)
    expect(FakeXhr.sent).toHaveLength(5)
    FakeXhr.okBeforeFailing = Infinity
    await sendDirect(file, () => undefined, new AbortController().signal)
    // Only what had not gone in went again, on the same target.
    expect(FakeXhr.sent).toHaveLength(20)
    expect(new Set(FakeXhr.sent).size).toBe(20)
    expect(
      post.mock.calls.filter((call) => call[0] === '/files/uploads'),
    ).toHaveLength(2) // the first file, and the second's fresh start
  }, 20_000)

  it('stops: the parts in flight end and the upload is dropped', async () => {
    const stop = new AbortController()
    const going = sendDirect(file, () => stop.abort(), stop.signal)
    await expect(going).rejects.toMatchObject({ name: 'AbortError' })
    expect(post).toHaveBeenCalledWith('/files/uploads/abort', { ticket: 't1' })
  })
})
