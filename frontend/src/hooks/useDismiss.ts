import { useEffect, useRef, type RefObject } from 'react'

/** Calls `onDismiss` on Escape or on a mousedown outside every element in
 * `refs` -- the one place that "click-outside / Escape closes it" lives, so
 * `Menu`, `Popover` and any future floating UI behave identically. Pass all
 * the elements that count as "inside" (e.g. both the panel and its trigger).
 * `onDismiss` is told which it was. */
export function useDismiss(
  open: boolean,
  refs: RefObject<HTMLElement | null>[],
  onDismiss: (how: 'escape' | 'outside') => void,
) {
  // Latest callback without re-subscribing listeners on every render.
  const onDismissRef = useRef(onDismiss)
  useEffect(() => {
    onDismissRef.current = onDismiss
  }, [onDismiss])
  const refsRef = useRef(refs)
  useEffect(() => {
    refsRef.current = refs
  }, [refs])

  useEffect(() => {
    if (!open) return
    function onPointerDown(e: MouseEvent) {
      // Inside a shadow root (a mounted app) `e.target` is the host element,
      // so ask the event's own path.
      const path = e.composedPath()
      if (refsRef.current.some((r) => r.current && path.includes(r.current)))
        return
      onDismissRef.current('outside')
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        e.stopPropagation()
        // Else the same key also closes the dialog this was opened in.
        e.preventDefault()
        onDismissRef.current('escape')
      }
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])
}
