import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { Link, Route, Routes } from 'react-router'
import { fakeServer } from '../components/files/testSupport'
import type { Citation } from '../api/citation'
import ReleaseCitationPage from './ReleaseCitationPage'
import { renderIn } from '../test/render'

afterEach(() => vi.unstubAllGlobals())

function cited(family: string): Citation {
  return {
    title: '',
    description: null,
    creators: [{ type: 'person', given: 'Ada', family }],
    contributors: [],
    licence: null,
    keywords: [],
    language: null,
    funding: [],
    related_identifiers: [],
    publisher: null,
    resource_type: 'Dataset',
  }
}

function release(name: string, family: string) {
  return {
    name,
    title: `Survey ${name}`,
    description: null,
    created_at: '2026-11-21T10:00:00+00:00',
    citation: cited(family),
  }
}

function renderAt(url: string) {
  const calls = fakeServer({
    '/api/citation/lists': {
      roles: ['Editor'],
      relations: ['Cites'],
      schemes: ['DOI'],
      resource_types: ['Dataset'],
      licences: {},
    },
    '/api/releases/v1': (_b: Record<string, unknown>, m: string) =>
      new Response(
        JSON.stringify(release('v1', m === 'PATCH' ? 'Saved' : 'One')),
        {
          headers: { 'content-type': 'application/json' },
        },
      ),
    '/api/releases/v2': release('v2', 'Two'),
  })
  renderIn(
    <>
      <Link to="/releases/v1/citation">to v1</Link>
      <Link to="/releases/v2/citation">to v2</Link>
      <Routes>
        <Route
          path="/releases/:name/citation"
          element={<ReleaseCitationPage />}
        />
      </Routes>
    </>,
    { at: url },
  )
  return calls
}

describe("a release's citation page", () => {
  it('corrects only the frozen citation and links back to the release', async () => {
    const calls = renderAt('/releases/v1/citation')
    expect(await screen.findByDisplayValue('One')).toBeInTheDocument()
    expect(
      screen.getByText(/Frozen from the project's citation on/),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'v1' })).toHaveAttribute(
      'href',
      '/releases/v1',
    )
    fireEvent.change(screen.getByDisplayValue('One'), {
      target: { value: 'Lovelace' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'PATCH')).toBe(true),
    )
    const sent = calls.find((c) => c.method === 'PATCH')!
    expect(sent.path).toBe('/api/releases/v1')
    expect(Object.keys(sent.body)).toEqual(['citation'])
    const body = sent.body.citation as Record<string, unknown>
    expect(body).not.toHaveProperty('title')
    expect(body).not.toHaveProperty('description')
    expect((body.creators as { family: string }[])[0].family).toBe('Lovelace')
  })

  it("never shows one release's draft on another", async () => {
    // v2 is read first, so coming back to it shows it at once (no loading
    // in between to start the editor afresh).
    renderAt('/releases/v2/citation')
    await screen.findByDisplayValue('Two')
    fireEvent.click(screen.getByRole('link', { name: 'to v1' }))
    fireEvent.change(await screen.findByDisplayValue('One'), {
      target: { value: 'Unsaved' },
    })
    fireEvent.click(screen.getByRole('link', { name: 'to v2' }))
    expect(await screen.findByDisplayValue('Two')).toBeInTheDocument()
    expect(screen.queryByDisplayValue('Unsaved')).not.toBeInTheDocument()
  })
})
