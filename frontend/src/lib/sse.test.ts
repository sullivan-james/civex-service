import { expect, it } from 'vitest'
import { readEvents } from './sse'

function streamOf(...chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c))
      controller.close()
    },
  })
}

it('reads data lines across chunks, skipping comments and what is not JSON', async () => {
  const seen: unknown[] = []
  for await (const value of readEvents(
    streamOf(
      'retry: 1000\ndata: [{"type":"hello"}]\n\n: .\n\nda',
      'ta: [{"type":"run","id":"a"}]\n\ndata: {oops\n\n',
    ),
  ))
    seen.push(value)
  expect(seen).toEqual([[{ type: 'hello' }], [{ type: 'run', id: 'a' }]])
})
