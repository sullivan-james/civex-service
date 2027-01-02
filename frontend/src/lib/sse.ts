/** The JSON values of a `text/event-stream` body, one per `data:` line, as
 * they arrive. A line that isn't JSON is skipped; ends when the stream does.
 * `onBytes` is told whenever anything comes, a keep-alive comment included. */
export async function* readEvents<T>(
  body: ReadableStream<Uint8Array>,
  onBytes?: () => void,
): AsyncGenerator<T> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) return
      onBytes?.()
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() ?? ''
      for (const line of lines) {
        if (!line.startsWith('data:')) continue
        let parsed: T
        try {
          parsed = JSON.parse(line.slice(5))
        } catch {
          continue
        }
        yield parsed
      }
    }
  } finally {
    // Left part way (the reader stopped listening): let the connection go.
    reader.cancel().catch(() => undefined)
  }
}
