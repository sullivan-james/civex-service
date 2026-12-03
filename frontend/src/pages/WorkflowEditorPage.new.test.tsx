import { afterEach, beforeAll, describe, expect, it } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import App from '../App'
import { fakeServer } from '../components/files/testSupport'
import { ThemeProvider } from '../hooks/useTheme'
import { ToastProvider } from '../components/ui/ToastProvider'

beforeAll(() => {
  window.matchMedia ??= ((query: string) => ({
    matches: false,
    media: query,
    addEventListener() {},
    removeEventListener() {},
  })) as unknown as typeof window.matchMedia
})
afterEach(() => {
  delete window.__CIVEX__
})

function openNew() {
  fakeServer({
    '/api/collections': [],
    '/api/schemas': [],
    '/api/steps': [],
    '/api/workflows': [],
    '/api/store/transfers': [],
    '/api/settings/ui': { show_advanced: false },
    '/api/retention/purged-history': { entries: 0 },
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <ToastProvider>
          <MemoryRouter initialEntries={['/workflows/new']}>
            <App />
          </MemoryRouter>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

const picker = () => screen.queryByText('Start from nothing')

async function pick(title: string) {
  const user = userEvent.setup()
  openNew()
  await user.click(await screen.findByText(title))
  await screen.findByRole('button', { name: /^Add a step/ })
  return user
}

async function addStep(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: /^Add a step/ }))
  await user.click(await screen.findByRole('button', { name: /^Command/ }))
}

describe('a new workflow stays in the builder', () => {
  for (const title of [
    'Start from nothing',
    'Fill a field from a file’s name',
  ]) {
    it(`after Add step (${title})`, async () => {
      const user = await pick(title)
      const before = screen.queryAllByRole('link', { name: 'Edit' }).length
      await addStep(user)
      await waitFor(
        () =>
          expect(
            screen.getAllByRole('link', { name: /^(Edit|Close)$/ }).length,
          ).toBeGreaterThan(before), // its Apply comes too
      )
      expect(picker()).toBeNull()
    })
  }

  it('after Edit on what starts it and Edit on a step', async () => {
    const user = await pick('Fill a field from a file’s name')
    await user.click(screen.getByRole('link', { name: 'Edit starts' }))
    expect(picker()).toBeNull()
    expect(screen.getByRole('link', { name: 'Close' })).toBeInTheDocument()
    await user.click(screen.getAllByRole('link', { name: 'Edit' })[0])
    expect(picker()).toBeNull()
    await user.click(screen.getByRole('link', { name: 'Close' }))
    expect(picker()).toBeNull()
    expect(
      screen.getByRole('button', { name: /^Add a step/ }),
    ).toBeInTheDocument()
  })

  it('is named on its Settings tab, which counts a missing name', async () => {
    const user = await pick('Start from nothing')
    expect(screen.queryByRole('tab', { name: 'Runs' })).toBeNull()
    await user.click(screen.getByRole('tab', { name: 'Settings' }))
    const name = screen.getByRole('textbox', { name: /Name/ })
    expect(name).toHaveValue('New workflow')
    await user.clear(name)
    expect(
      screen.getByRole('tab', { name: 'Settings: 1 to fix' }),
    ).toBeInTheDocument()
    await user.type(name, 'Tidy')
    expect(screen.getByRole('tab', { name: 'Settings' })).toBeInTheDocument()
  })
})
