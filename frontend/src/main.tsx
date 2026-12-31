import './index.css'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router'
import { QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import { ThemeProvider } from './hooks/useTheme'
import { applyUiSize } from './hooks/useUiSize'
import { ToastProvider } from './components/ui/ToastProvider'
import { AppErrorBoundary } from './components/RouteErrorBoundary'
import { createQueryClient } from './queryClient'
import { applyBootTheme, basePath } from './utils/host'
import { loadExtensions } from './utils/extensions'

const queryClient = createQueryClient()

// The chosen size before the first paint, so a page never flashes at another.
applyUiSize()
// A host's colours, likewise before the first paint.
applyBootTheme()

// A file dropped beside a drop zone would replace the app with that file, and
// with it whatever was typed. Zones take their own drops first.
const refuseFiles = (e: DragEvent) => {
  if (e.defaultPrevented || !e.dataTransfer?.types.includes('Files')) return
  // The browser's own file box takes a dropped file by itself.
  if (e.target instanceof HTMLInputElement && e.target.type === 'file') return
  e.preventDefault()
  e.dataTransfer.dropEffect = 'none'
}
window.addEventListener('dragover', refuseFiles)
window.addEventListener('drop', refuseFiles)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          {/* Under a host the app lives at its `<base href>` (`utils/host`). */}
          <BrowserRouter basename={basePath() || undefined}>
            <AppErrorBoundary>
              <App />
            </AppErrorBoundary>
          </BrowserRouter>
        </ToastProvider>
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)

// A host's extensions draw into named slots (`utils/slots`), which update as
// they register, so the app doesn't wait for them.
void loadExtensions()
