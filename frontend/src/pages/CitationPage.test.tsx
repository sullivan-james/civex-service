import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { ToastProvider } from '../components/ui/ToastProvider'
import { fakeServer } from '../components/files/testSupport'
import type { Citation } from '../api/citation'
import CitationPage from './CitationPage'

afterEach(() => vi.unstubAllGlobals())

const CITED: Citation = {
  title: 'Seal survey',
  description: null,
  creators: [{ type: 'person', given: 'Ada', family: 'Lovelace' }],
  contributors: [],
  licence: { spdx_id: 'CC-BY-4.0', name: 'Creative Commons Attribution' },
  keywords: ['seals'],
  language: 'en',
  funding: [],
  related_identifiers: [],
  publisher: null,
  resource_type: 'Dataset',
}

const LISTS = {
  roles: ['DataCollector', 'Editor'],
  relations: ['IsSupplementTo', 'Cites'],
  schemes: ['DOI', 'URL'],
  resource_types: ['Dataset'],
  licences: {
    'CC-BY-4.0': 'Creative Commons Attribution 4.0 International',
    'ODbL-1.0': 'Open Data Commons Open Database License v1.0',
  },
}

function renderPage() {
  const calls = fakeServer({
    '/api/citation/lists': LISTS,
    '/api/citation': (body: Record<string, unknown>, method: string) =>
      new Response(
        JSON.stringify(method === 'PATCH' ? { ...CITED, ...body } : CITED),
        {
          headers: { 'content-type': 'application/json' },
        },
      ),
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>
          <CitationPage />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
  return calls
}

describe('the citation page', () => {
  it('edits names given and family apart and saves the whole citation', async () => {
    const calls = renderPage()
    expect(await screen.findByDisplayValue('Lovelace')).toBeInTheDocument()
    fireEvent.change(screen.getByDisplayValue('Ada'), {
      target: { value: 'Ada Augusta' },
    })
    fireEvent.click(screen.getAllByRole('button', { name: 'Add' })[1])
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'PATCH')).toBe(true),
    )
    const sent = calls.find((c) => c.method === 'PATCH')!
      .body as unknown as Citation
    expect(sent.creators[0]).toMatchObject({
      given: 'Ada Augusta',
      family: 'Lovelace',
    })
    // A contributor is added with a DataCite role.
    expect(sent.contributors[0].role).toBe('DataCollector')
    expect(sent.keywords).toEqual(['seals'])
  })

  it('sends a new licence by its id alone, never the last name', async () => {
    const calls = renderPage()
    await screen.findByDisplayValue('Lovelace')
    await screen.findByRole('option', { name: /ODbL-1.0/ })
    fireEvent.change(screen.getByLabelText('Licence'), {
      target: { value: 'ODbL-1.0' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'PATCH')).toBe(true),
    )
    const sent = calls.find((c) => c.method === 'PATCH')!
      .body as unknown as Citation
    expect(sent.licence).toEqual({ spdx_id: 'ODbL-1.0' })
  })
})
