import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router'
import FileImportRunPage from './FileImportRunPage'
import { EMPTY } from '../components/fileImport/plan'
import { renderIn } from '../test/render'
import { json, onFetch } from '../test/server'

const RUN = {
  id: 'r1',
  folder: '/data/trip',
  spec: { ...EMPTY, name: 'Trip', collection: 'study' },
  saved: null,
  status: 'done',
  started: 0,
  finished: 1,
  checkpoint: null,
  limit: null,
  total_files: 3,
  total_bytes: 300,
  done_files: 3,
  done_bytes: 300,
  counts: { added: 2, left: 1 },
  error: null,
  counted: true,
  confirmed_bytes: null,
  needs_confirm: null,
}
const LEFT = {
  path: 'a/one.wav',
  size: 100,
  state: 'left',
  case: 'same_file_other_values',
  reason: null,
  values: null,
  record_id: null,
}
const job = (status: string, error: string | null = null) => ({
  id: 'd1',
  kind: 'decide',
  run_id: 'r1',
  status,
  progress: null,
  result: null,
  error,
})

afterEach(() => vi.unstubAllGlobals())

const renderPage = () =>
  renderIn(
    <Routes>
      <Route path="/import-files/runs/:id" element={<FileImportRunPage />} />
    </Routes>,
    { at: '/import-files/runs/r1' },
  )

describe('a run of a folder import', () => {
  it('says why a decision about the files left out failed', async () => {
    onFetch((url) => {
      if (url.pathname === '/api/file-imports/runs/r1') return json(RUN)
      if (url.pathname === '/api/file-imports/runs/r1/files')
        return json(
          url.searchParams.get('case') === 'same_file_other_values'
            ? [LEFT]
            : [],
        )
      if (url.pathname === '/api/file-imports/runs/r1/decide')
        return json(job('running'), 202)
      if (url.pathname === '/api/file-imports/jobs/d1')
        return json(job('failed', 'The drive is not connected.'))
      return json([])
    })
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Add' }))
    expect(
      await screen.findByText('The drive is not connected.'),
    ).toBeInTheDocument()
    // The files are still there to decide about.
    expect(await screen.findByText('a/one.wav')).toBeInTheDocument()
  })

  it('says so when the files left out cannot be listed', async () => {
    onFetch((url) => {
      if (url.pathname === '/api/file-imports/runs/r1') return json(RUN)
      if (url.pathname === '/api/file-imports/runs/r1/files')
        return json({ detail: 'The list could not be read.' }, 400)
      return json([])
    })
    renderPage()
    expect(
      (await screen.findAllByText('The list could not be read.')).length,
    ).toBeGreaterThan(0)
    expect(screen.getByText('Not brought in')).toBeInTheDocument()
  })
})
