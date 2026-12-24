import { useState, type ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { MemoryRouter, type InitialEntry } from 'react-router'
import { ThemeProvider } from '../hooks/useTheme'
import { ToastProvider } from '../components/ui/ToastProvider'

interface Around {
  /** The address the page is at (or those visited, the last one shown). */
  at?: InitialEntry | InitialEntry[]
  /** The queries' cache, for a test that fills or reads it. */
  client?: QueryClient
  theme?: boolean
  /** Off for a test that says nothing at all is drawn. */
  toasts?: boolean
}

/** What the app has around every page. A failed query is not asked again. */
export function Providers({
  at = '/',
  client,
  theme,
  toasts = true,
  children,
}: Around & { children: ReactNode }) {
  const [own] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  )
  const page = (
    <MemoryRouter initialEntries={Array.isArray(at) ? at : [at]}>
      {children}
    </MemoryRouter>
  )
  const told = toasts ? <ToastProvider>{page}</ToastProvider> : page
  return (
    <QueryClientProvider client={client ?? own}>
      {theme ? <ThemeProvider>{told}</ThemeProvider> : told}
    </QueryClientProvider>
  )
}

/** `render`, with what the app has around every page; so is what `rerender`
 * is given. */
export const renderIn = (ui: ReactNode, around: Around = {}) =>
  render(ui, {
    wrapper: ({ children }) => <Providers {...around}>{children}</Providers>,
  })
