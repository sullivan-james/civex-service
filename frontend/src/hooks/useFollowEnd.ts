import { useCallback, useLayoutEffect, useRef, type UIEvent } from 'react'

/** Keeps a scrolling box at its end as `content` grows, while it is read at
 * the end; scrolled up, it stays where it is. Give the box both. */
export function useFollowEnd<T extends HTMLElement>(content: unknown) {
  const ref = useRef<T>(null)
  const atEnd = useRef(true)
  useLayoutEffect(() => {
    const el = ref.current
    if (el && atEnd.current) el.scrollTop = el.scrollHeight
  }, [content])
  const onScroll = useCallback((e: UIEvent<T>) => {
    const el = e.currentTarget
    atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
  }, [])
  return { ref, onScroll }
}
