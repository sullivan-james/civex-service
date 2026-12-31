import { useEffect, type RefObject } from 'react'

const showsDialog = (el: Element) =>
  !!document.querySelector(':modal') ||
  !!(el.getRootNode() as Document | ShadowRoot).querySelector(':modal')

/** Keeps the messages in `ref` over an open dialog, which is otherwise drawn
 * over everything else on the page. As a popover they are in the browser's top
 * layer, where the last one shown is on top: so they are shown again for each
 * `newest`. The page beside a dialog takes no clicks, so one on a message is
 * handed to its button (or goes nowhere) instead of closing the dialog. */
export function useAboveDialogs(
  ref: RefObject<HTMLElement | null>,
  newest: number | undefined,
) {
  useEffect(() => {
    const el = ref.current
    if (!el?.showPopover) return
    if (el.popover !== 'manual') el.popover = 'manual'
    if (el.matches(':popover-open')) {
      if (newest === undefined || !showsDialog(el)) return
      el.hidePopover()
    }
    el.showPopover()
  }, [ref, newest])

  useEffect(() => {
    const over = (el: Element, e: MouseEvent) => {
      const r = el.getBoundingClientRect()
      return (
        e.clientX >= r.left &&
        e.clientX <= r.right &&
        e.clientY >= r.top &&
        e.clientY <= r.bottom
      )
    }
    const take = (e: MouseEvent) => {
      const el = ref.current
      if (!el || !e.isTrusted || e.composedPath().includes(el)) return
      if (!showsDialog(el)) return
      const message = [...el.children].find((c) => over(c, e))
      if (!message) return
      e.preventDefault()
      e.stopPropagation()
      if (e.type === 'click')
        [...message.querySelectorAll('button')].find((b) => over(b, e))?.click()
    }
    window.addEventListener('mousedown', take, true)
    window.addEventListener('click', take, true)
    return () => {
      window.removeEventListener('mousedown', take, true)
      window.removeEventListener('click', take, true)
    }
  }, [ref])
}
