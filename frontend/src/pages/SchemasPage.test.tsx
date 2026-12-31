import { describe, it, expect, vi, afterEach } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router'
import SchemasPage from './SchemasPage'
import { renderIn } from '../test/render'
import { json, onFetch } from '../test/server'

afterEach(() => vi.unstubAllGlobals())

describe('SchemasPage', () => {
  it('goes on to a schema made from a list’s New schema…, for its fields', async () => {
    onFetch((_url, init) =>
      init?.method === 'POST' ? json({ id: 's1', name: 'visit' }) : json([]),
    )
    renderIn(
      <Routes>
        <Route path="/schemas" element={<SchemasPage />} />
        <Route path="/schemas/:id" element={<p>the schema’s page</p>} />
      </Routes>,
      { at: '/schemas?new=1' },
    )
    await userEvent.type(await screen.findByLabelText(/^Name/), 'Visit')
    await userEvent.click(screen.getByRole('button', { name: 'Create schema' }))
    expect(await screen.findByText('the schema’s page')).toBeInTheDocument()
  })
})
