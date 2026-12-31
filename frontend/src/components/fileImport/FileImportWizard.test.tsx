import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderIn } from '../../test/render'
import { json, onFetch } from '../../test/server'
import { basePath } from '../../utils/host'
import { FileImportWizard } from './FileImportWizard'
import { EMPTY } from './plan'

const draftKey = () => `civex:import-draft:${basePath()}`
const job = (over: object) => ({
  id: 's1',
  kind: 'scan',
  run_id: null,
  status: 'running',
  progress: null,
  result: null,
  error: null,
  ...over,
})

beforeEach(() => {
  localStorage.setItem(
    draftKey(),
    JSON.stringify({
      plan: { ...EMPTY, last_folder: '/data/trip' },
      saved: null,
    }),
  )
})
afterEach(() => {
  localStorage.removeItem(draftKey())
  vi.unstubAllGlobals()
})

it('says so when the scan it started can no longer be asked about', async () => {
  onFetch((url) => {
    if (url.pathname === '/api/file-imports/scan') return json(job({}), 202)
    if (url.pathname === '/api/file-imports/jobs/s1')
      return json({ detail: "That scan isn't here any more." }, 404)
    return json([])
  })
  renderIn(<FileImportWizard />)
  await userEvent.click(screen.getByRole('button', { name: 'Go on with it' }))
  expect(
    await screen.findByText("That scan isn't here any more."),
  ).toBeInTheDocument()
})

it('says so when a scan cannot be stopped', async () => {
  onFetch((url) => {
    if (url.pathname === '/api/file-imports/scan') return json(job({}), 202)
    if (url.pathname === '/api/file-imports/jobs/s1') return json(job({}))
    if (url.pathname === '/api/file-imports/jobs/s1/stop')
      return json({ detail: 'It could not be stopped.' }, 400)
    return json([])
  })
  renderIn(<FileImportWizard />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Go on with it' }))
  await user.click(await screen.findByRole('button', { name: 'Stop' }))
  expect(
    await screen.findByText('It could not be stopped.'),
  ).toBeInTheDocument()
})

it('does not offer a draft kept in a shape it cannot read', () => {
  localStorage.setItem(draftKey(), JSON.stringify({}))
  onFetch(() => json([]))
  renderIn(<FileImportWizard />)
  expect(
    screen.queryByRole('button', { name: 'Go on with it' }),
  ).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Choose…' })).toBeInTheDocument()
})
