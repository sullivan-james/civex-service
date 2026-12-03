import { useLayoutEffect, useRef } from 'react'

/** A log that follows its newest line while it is read at the bottom; scrolled
 * up, it stays where it is. */
export default function LiveLog({
  lines,
  label = 'Log',
  empty,
}: {
  lines: string[]
  label?: string
  /** Said while there is nothing yet. */
  empty?: string
}) {
  const ref = useRef<HTMLPreElement>(null)
  const atEnd = useRef(true)
  useLayoutEffect(() => {
    const el = ref.current
    if (el && atEnd.current) el.scrollTop = el.scrollHeight
  }, [lines])
  if (lines.length === 0 && !empty) return null
  return (
    <pre
      ref={ref}
      aria-label={label}
      onScroll={(e) => {
        const el = e.currentTarget
        atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
      }}
      className="max-h-[60vh] min-h-24 overflow-auto rounded-md border border-border bg-canvas-inset p-3 font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]"
    >
      {lines.length === 0 ? (
        <span className="text-fg-muted">{empty}</span>
      ) : (
        lines.map((l, k) => (
          <div key={k} className="flex gap-3">
            <span
              aria-hidden
              className="w-8 shrink-0 select-none text-right text-fg-subtle"
            >
              {k + 1}
            </span>
            <span className="min-w-0">{l || ' '}</span>
          </div>
        ))
      )}
    </pre>
  )
}
