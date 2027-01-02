import { focusedElement } from '../../utils/host'
import {
  createContext,
  useContext,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'

type ModalSize = 'sm' | 'md' | 'lg' | 'xl' | '2xl'

// max-w-2xl covers ordinary form dialogs; xl/2xl exist for the code-editor
// style modals (plugin/workflow editors) that need real width for CodeMirror.
const sizeClasses: Record<ModalSize, string> = {
  sm: 'max-w-sm',
  md: 'max-w-md',
  lg: 'max-w-2xl',
  xl: 'max-w-3xl',
  '2xl': 'max-w-5xl',
}

const ModalTitleContext = createContext<string | null>(null)

interface ModalProps {
  onClose: () => void
  size?: ModalSize
  children: ReactNode
  className?: string
  /** Set false to block Escape and backdrop-click dismissal, e.g. while a
   * confirmation's request is in flight. Defaults to true. */
  dismissible?: boolean
}

/** Accessible modal built on native <dialog>/showModal(), which supplies the
 * focus trap and top-layer stacking for free. Renders only while mounted by
 * the caller (the existing `{open && <Modal>...}` convention across the
 * app) -- mount triggers showModal(), unmount restores focus to whatever was
 * focused beforehand. */
export function Modal({
  onClose,
  size = 'md',
  children,
  className = '',
  dismissible = true,
}: ModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  // Read before anything in the dialog is drawn: a control with `autoFocus`
  // takes the focus before the effects below run.
  const [trigger] = useState(focusedElement)
  const askedRef = useRef<HTMLElement | null>(null)

  useLayoutEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    // 'cancel' fires (Escape) before 'close' and is the only one cancelable --
    // blocking it keeps the dialog open without touching the onClose wiring.
    const handleCancel = (e: Event) => {
      if (!dismissible) e.preventDefault()
    }
    dialog.addEventListener('cancel', handleCancel)
    // Not for one shown again since (the event comes a moment later).
    const handleClose = () => {
      if (!dialog.open) onClose()
    }
    dialog.addEventListener('close', handleClose)
    return () => {
      dialog.removeEventListener('cancel', handleCancel)
      dialog.removeEventListener('close', handleClose)
    }
  }, [onClose, dismissible])

  useLayoutEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    // showModal() moves the focus to the first control (the ×), away from the
    // one that asked for it.
    const focused = focusedElement()
    if (focused instanceof HTMLElement && dialog.contains(focused))
      askedRef.current = focused
    if (!dialog.open) dialog.showModal()
    askedRef.current?.focus()
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previousOverflow
      // Closed first: while it is open the page behind is inert, and would not
      // take the focus back. (The listeners above are gone by now, so this
      // tells nobody.)
      if (dialog.open) dialog.close()
      if (trigger instanceof HTMLElement) trigger.focus()
    }
  }, [trigger])

  return (
    <dialog
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      onMouseDown={(e) => {
        if (dismissible && e.target === dialogRef.current)
          dialogRef.current?.close()
      }}
      // A <dialog> takes the browser's own text colour (CanvasText), not the
      // page's, so it is set here or every popup is dark text in dark mode.
      className="fixed inset-0 m-0 h-full max-h-none w-full max-w-none border-0 bg-transparent p-4 flex items-center justify-center text-fg backdrop:bg-overlay-scrim"
    >
      {/* A form around the body and footer passes the height limit on, so the
          body still scrolls inside it on a short screen. */}
      <div
        className={`bg-canvas rounded-lg border border-border shadow-lg w-full max-h-full flex flex-col [&>form]:flex [&>form]:min-h-0 [&>form]:flex-col ${sizeClasses[size]} ${className}`}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <ModalTitleContext.Provider value={titleId}>
          {children}
        </ModalTitleContext.Provider>
      </div>
    </dialog>
  )
}

export function ModalHeader({
  children,
  onClose,
}: {
  children: ReactNode
  onClose?: () => void
}) {
  const titleId = useContext(ModalTitleContext)
  return (
    <div className="flex items-center justify-between gap-4 px-5 py-4 border-b border-border shrink-0">
      <h2
        id={titleId ?? undefined}
        className="min-w-0 text-base font-semibold text-fg [overflow-wrap:anywhere]"
      >
        {children}
      </h2>
      {onClose && (
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="-my-1 -mr-2 inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-md text-xl leading-none text-fg-muted hover:text-fg"
        >
          ×
        </button>
      )}
    </div>
  )
}

export function ModalBody({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <div className={`flex-1 min-h-0 overflow-y-auto p-5 ${className}`}>
      {children}
    </div>
  )
}

export function ModalFooter({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-wrap justify-end gap-2 px-5 py-4 border-t border-border shrink-0">
      {children}
    </div>
  )
}
