import { Component, type ErrorInfo, type ReactNode } from 'react'
import { useLocation } from 'react-router'
import { basePath } from '../utils/host'
import { Button } from './ui'

interface BoundaryProps {
  children: ReactNode
  /** Changing this value clears a caught error (e.g. on navigation). */
  resetKey: string
  /** Around the whole app: nothing else is left on screen when it fails. */
  whole?: boolean
}

interface BoundaryState {
  error: Error | null
}

/** Whether a page's code could not be fetched (as each browser words it):
 * civex was updated since this window opened, or the connection dropped. */
const isMissingCode = (error: Error) =>
  /dynamically imported module|module script failed|preload CSS/i.test(
    String(error?.message),
  )

class Boundary extends Component<BoundaryProps, BoundaryState> {
  state: BoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): BoundaryState {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Route render error', error, info.componentStack)
  }

  componentDidUpdate(prev: BoundaryProps) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) {
      this.setState({ error: null })
    }
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    // A failed lazy-chunk import after a deploy is the most common cause
    // here; a reload fetches the fresh asset manifest.
    const missing = isMissingCode(error)
    const message = (
      <div
        role="alert"
        className="bg-danger-subtle border border-danger-subtle-border rounded-md px-6 py-8 text-center space-y-3"
      >
        <p className="text-sm font-medium text-danger">
          {this.props.whole
            ? 'Something went wrong, and civex can’t be shown.'
            : 'Something went wrong loading this page.'}
        </p>
        {missing ? (
          <p className="text-sm text-fg-muted">
            civex may have been updated since you opened it, or the connection
            dropped. Reload to try again.
          </p>
        ) : (
          <p className="text-xs text-fg-muted font-mono break-words">
            {error.message}
          </p>
        )}
        <div className="flex flex-wrap justify-center gap-2">
          <Button onClick={() => window.location.reload()}>Reload</Button>
          {/* A page that fails each time fails after a reload too. A plain
              link: it starts the app afresh. */}
          <Button variant="ghost" href={`${basePath()}/`}>
            Go to Home
          </Button>
        </div>
      </div>
    )
    return this.props.whole ? (
      <main className="mx-auto max-w-2xl p-6">{message}</main>
    ) : (
      message
    )
  }
}

/** Where the app is. The query is part of it: a filter or tab that a page
 * fails on is left by choosing another. */
function useAddress() {
  const { pathname, search } = useLocation()
  return pathname + search
}

/** Catches render errors and failed lazy-route loads below it so one broken
 * page doesn't blank the whole app; navigating elsewhere clears the error. */
export function RouteErrorBoundary({ children }: { children: ReactNode }) {
  return <Boundary resetKey={useAddress()}>{children}</Boundary>
}

/** The same around everything, for an error in what is drawn around the pages
 * (the navigation, the status bar), which would otherwise leave a blank
 * window. */
export function AppErrorBoundary({ children }: { children: ReactNode }) {
  return (
    <Boundary resetKey={useAddress()} whole>
      {children}
    </Boundary>
  )
}
