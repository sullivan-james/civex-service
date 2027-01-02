import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  Toast,
  type ToastAction,
  type ToastData,
  type ToastVariant,
} from './Toast'
import { ApiError, ConnectionError } from '../../api/client'
import { useAboveDialogs } from '../../hooks/useAboveDialogs'

const MAX_VISIBLE = 3
const DEFAULT_DURATION = 5000

export interface ToastOptions {
  action?: ToastAction
  duration?: number
}

interface ToastContextValue {
  success: (message: string, options?: ToastOptions) => void
  error: (message: string, options?: ToastOptions) => void
  info: (message: string, options?: ToastOptions) => void
}

const ToastContext = createContext<ToastContextValue | null>(null)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastData[]>([])
  const idRef = useRef(0)

  const dismiss = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const push = useCallback(
    (variant: ToastVariant, message: string, options?: ToastOptions) => {
      const id = ++idRef.current
      // Errors persist until dismissed; everything else auto-dismisses.
      const duration =
        options?.duration ?? (variant === 'error' ? null : DEFAULT_DURATION)
      setToasts((prev) => {
        const next = [
          // The same error again is one error, said again.
          ...prev.filter(
            (t) =>
              variant !== 'error' ||
              t.variant !== 'error' ||
              t.message !== message,
          ),
          { id, message, variant, action: options?.action, duration },
        ]
        if (next.length <= MAX_VISIBLE) return next
        // The oldest makes room, but an error stays until it is dismissed
        // while there is anything else to drop.
        const drop = next.slice(0, -1).findIndex((t) => t.variant !== 'error')
        return next.filter((_, i) => i !== Math.max(0, drop))
      })
    },
    [],
  )

  const value = useMemo<ToastContextValue>(
    () => ({
      success: (message, options) => push('success', message, options),
      error: (message, options) => push('error', message, options),
      info: (message, options) => push('info', message, options),
    }),
    [push],
  )

  // The safety net for a request that failed where nothing was listening: the
  // person who asked for it is told, rather than nothing happening. Only the
  // app's own requests: when mounted, the page's other rejections come here
  // too, and a fault in the code is for the console.
  useEffect(() => {
    const onRejection = ({ reason }: PromiseRejectionEvent) => {
      if (reason instanceof ApiError || reason instanceof ConnectionError)
        push('error', reason.message)
    }
    window.addEventListener('unhandledrejection', onRejection)
    return () => window.removeEventListener('unhandledrejection', onRejection)
  }, [push])

  const box = useRef<HTMLDivElement>(null)
  useAboveDialogs(box, toasts[toasts.length - 1]?.id)

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        ref={box}
        aria-live="polite"
        className="fixed inset-auto bottom-4 right-4 z-50 m-0 flex w-80 overflow-visible border-0 bg-transparent p-0 max-w-[calc(100vw-2rem)] flex-col gap-2 sm:bottom-6 sm:right-6"
      >
        {toasts.map((toast) => (
          <Toast key={toast.id} toast={toast} onDismiss={dismiss} />
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast must be used within a ToastProvider')
  return ctx
}
