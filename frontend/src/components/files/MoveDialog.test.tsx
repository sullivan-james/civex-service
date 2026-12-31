import { describe, it, expect, vi, afterEach } from 'vitest'
import { screen } from '@testing-library/react'
import { MoveDialog } from './MoveDialog'
import { fakeServer, json, volume } from './testSupport'
import { renderIn } from '../../test/render'

afterEach(() => vi.unstubAllGlobals())

describe('MoveDialog', () => {
  it('says why what would move could not be worked out', async () => {
    fakeServer({
      '/api/file-access/files': { items: [], total: 0, summary: [] },
      '/api/file-access/gather': () =>
        json({ detail: 'The project is being moved.' }, 503),
      '/api/store/volumes': [volume('archive')],
    })
    renderIn(<MoveDialog what="2 files" pick={{}} onClose={() => {}} />)
    expect(
      await screen.findByText('The project is being moved.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Move' })).toBeDisabled()
  })
})
