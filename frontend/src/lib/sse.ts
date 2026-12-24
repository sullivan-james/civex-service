/** The JSON values of a `text/event-stream` body, one per `data:` line, as
 * they arrive. A line that isn't JSON is skipped; ends when the stream does. */
export async function* readEvents<T>(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<T> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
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
}
