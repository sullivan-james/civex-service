import { describe, it, expect, vi, afterEach } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import MapSection from './MapSection'
import { renderIn } from '../../test/render'
import { json, onFetch } from '../../test/server'

afterEach(() => vi.unstubAllGlobals())

describe('MapSection', () => {
  it('says when the map settings could not be read', async () => {
    onFetch(() => json({ detail: 'The project is being moved.' }, 503))
    renderIn(<MapSection />)
    expect(
      await screen.findByText('The project is being moved.'),
    ).toBeInTheDocument()
  })

  it('keeps the address typed when it could not be saved', async () => {
    onFetch((_url, init) =>
      init?.method === 'PATCH'
        ? json({ detail: 'The project is being moved.' }, 503)
        : json({ tile_url: null, attribution: null }),
    )
    renderIn(<MapSection />)
    const url = await screen.findByLabelText(/Map tile URL/)
    await userEvent.type(url, 'https://tiles.example')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(
      await screen.findByText('The project is being moved.'),
    ).toBeInTheDocument()
    expect(url).toHaveValue('https://tiles.example')
  })
})
