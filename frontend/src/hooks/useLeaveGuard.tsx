import { useEffect, useRef, useState } from 'react'
import { useHref } from 'react-router'
import {
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
} from '../components/ui/Modal'
import { Button } from '../components/ui/Button'

/** The link a click would follow away from the page, if it is one: a plain
 * left click on an `<a href>` of this site whose path is outside `here`. */
function leavingLink(e: MouseEvent, here: string): HTMLAnchorElement | null {
  if (e.defaultPrevented || e.button !== 0) return null
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return null
  const a = e
    .composedPath()
    .find((n): n is HTMLAnchorElement => n instanceof HTMLAnchorElement)
  if (!a || !a.href || a.target === '_blank' || a.hasAttribute('download'))
    return null
  const to = new URL(a.href, window.location.href)
  if (to.origin !== window.location.origin) return null
  // Tabs and parts of the same page (?tab=, its own sub-paths) are not leaving.
  const p = to.pathname
  const root = here.replace(/\/$/, '')
  return p === here || (root && p.startsWith(`${root}/`)) ? null : a
}

/** While `dirty`, leaving the page asks first: closing or reloading the tab
 * (the browser's own question) and following a link in the app, here or in
 * the page around it ("You have unsaved changes. Leave without saving?", Leave
 * or Stay). `base`: the page's own path, whose sub-paths are part of it.
 * Returns the question to render. */
export function useLeaveGuard(dirty: boolean, base?: string) {
  const within = useHref(base ?? '.')
  const [asked, setAsked] = useState<HTMLAnchorElement | null>(null)
  const letThrough = useRef(false)

  useEffect(() => {
    if (!dirty) return
    const here = base ? within : window.location.pathname
    const unload = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    const click = (e: MouseEvent) => {
      if (letThrough.current) return
      const a = leavingLink(e, here)
      if (!a) return
      e.preventDefault()
      e.stopPropagation()
      setAsked(a)
    }
    window.addEventListener('beforeunload', unload)
    document.addEventListener('click', click, true)
    return () => {
      window.removeEventListener('beforeunload', unload)
      document.removeEventListener('click', click, true)
    }
  }, [dirty, base, within])

  const leave = () => {
    const a = asked
    setAsked(null)
    if (!a) return
    letThrough.current = true
    try {
      a.click()
    } finally {
      letThrough.current = false
    }
  }

  return asked ? (
    <Modal onClose={() => setAsked(null)} size="sm">
      <ModalHeader onClose={() => setAsked(null)}>Unsaved changes</ModalHeader>
      <ModalBody>
        <p className="text-sm text-fg">
          You have unsaved changes. Leave without saving?
        </p>
      </ModalBody>
      <ModalFooter>
        <Button variant="ghost" onClick={() => setAsked(null)}>
          Stay
        </Button>
        <Button variant="danger" onClick={leave}>
          Leave
        </Button>
      </ModalFooter>
    </Modal>
  ) : null
}
