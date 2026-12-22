import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import { fakeServer } from '../components/files/testSupport'
import ReleaseCodeFilePage from './ReleaseCodeFilePage'

function renderWith(body: unknown) {
  fakeServer({ '/api/releases/v1/code/steps/a/run.sh': body } as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const { container } = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/releases/v1/code/steps/a/run.sh']}>
        <Routes>
          <Route
            path="/releases/:name/code/*"
            element={<ReleaseCodeFilePage />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return container
}

const file = {
  name: 'steps/a/run.sh',
  size: 30,
  checked: true,
  flag: 'a password, key or token written out',
  line: 2,
  included: false,
}

describe('ReleaseCodeFilePage', () => {
  it('shows the text with the flagged line marked', async () => {
    const container = renderWith({ file, text: 'echo hi\nPGPASSWORD=x psql' })
    expect(await screen.findByText(/Line 2: looks like/)).toBeInTheDocument()
    const marked = container.querySelector('[data-flagged]')
    expect(marked?.textContent).toContain('PGPASSWORD=x psql')
  })

  it('names a file it does not show', async () => {
    renderWith({
      file: { ...file, checked: false, flag: null, line: null },
      text: null,
    })
    expect(
      await screen.findByText('Not shown: not text, or over 1 MiB.'),
    ).toBeInTheDocument()
  })
})
