import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient } from '@tanstack/react-query'
import { filesApi } from '../../api/files'
import { ImportWizard } from './ImportWizard'
import { renderIn } from '../../test/render'
import { json, onFetch } from '../../test/server'

const SHEET = {
  filename: 'people.csv',
  sheets: [],
  sheet: null,
  total: 3,
  columns: [
    { heading: 'ID', label: 'ID', key: 'id', dtype: 'string', blanks: 0 },
    { heading: 'Age', label: 'Age', key: 'age', dtype: 'integer', blanks: 0 },
  ],
  rows: [
    ['007', '31'],
    ['012', 'x'],
    ['100', '40'],
  ],
}
const part = (over: object) => ({
  start: 0,
  read: 3,
  created: 2,
  updated: 0,
  unchanged: 0,
  skipped: 1,
  problems: ["Row 3: age: 'x' is not a whole number"],
  done: true,
  ...over,
})

let runs: {
  check: boolean
  batch: string | null
  body: Record<string, unknown>
}[]
let failSave: boolean
let failBatch: boolean

beforeEach(() => {
  runs = []
  failSave = false
  failBatch = false
  vi.spyOn(filesApi, 'uploadBatch').mockImplementation(async (files, on) => {
    on?.({ loaded: files[0].size, total: files[0].size, saving: false })
    return {
      files: [
        {
          sha256: 'abc',
          filename: files[0].name,
          size: files[0].size,
          volume: 'default',
        },
      ],
      stopped: null,
    }
  })
  onFetch((url, init) => {
    const body = init?.body ? JSON.parse(String(init.body)) : null
    if (url.pathname === '/api/schemas') return json([])
    if (url.pathname === '/api/import/inspect') return json(SHEET)
    if (url.pathname === '/api/audit/batches')
      return failBatch
        ? json({ detail: 'The connection was lost.' }, 500)
        : json({ id: 'batch1', kind: 'import' }, 201)
    if (url.pathname === '/api/import/run') {
      const headers = new Headers(init?.headers as HeadersInit)
      runs.push({
        check: body.check,
        batch: headers.get('X-Civex-Batch'),
        body,
      })
      if (!body.check && failSave)
        return json({ detail: 'The connection was lost.' }, 500)
      return json(part({}))
    }
    return json({})
  })
})
afterEach(() => vi.unstubAllGlobals())

function renderWizard(project = false) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return renderIn(
    <ImportWizard
      collection={project ? undefined : 'study'}
      collectionId={project ? undefined : 'c1'}
      collections={project ? [] : undefined}
      recordsHref={(kind, name) => `/collections/${name}?schema=${kind}`}
    />,
    { client },
  )
}

async function chooseFile() {
  const user = userEvent.setup()
  const input = screen.getByLabelText('Spreadsheet file')
  await user.upload(
    input,
    new File(['ID,Age\n007,31\n'], 'people.csv', { type: 'text/csv' }),
  )
  await screen.findByText('Where do the columns go?')
  return user
}

describe('ImportWizard', () => {
  it('goes from the file to the columns, a check and the import', async () => {
    renderWizard()
    const user = await chooseFile()

    // A new kind named after the file, with a field made for each column.
    expect(screen.getByLabelText('Name of the new kind of record')).toHaveValue(
      'People',
    )
    expect(screen.getByLabelText('What Age holds')).toHaveValue('integer')
    // The type is the person's to change.
    await user.selectOptions(screen.getByLabelText('What Age holds'), 'string')
    await user.selectOptions(screen.getByLabelText('What Age holds'), 'integer')

    await user.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText("Rows that won't be saved")
    expect(
      screen.getByText("Row 3: age: 'x' is not a whole number", {
        selector: 'li',
      }),
    ).toBeInTheDocument()
    expect(screen.getByText('To add').nextSibling).toHaveTextContent('2')
    expect(screen.getByText('Not saved').nextSibling).toHaveTextContent('1')
    expect(runs.map((r) => r.check)).toEqual([true])
    expect(runs[0].body.kind).toBe('people')
    expect(runs[0].body.kind_label).toBe('People')

    await user.click(screen.getByRole('button', { name: 'Import 2 rows' }))
    await screen.findByText('Done')
    // Saved in one event of history, after a check that kept nothing.
    expect(runs.map((r) => [r.check, r.batch])).toEqual([
      [true, null],
      [false, 'batch1'],
    ])
    expect(screen.getByText('2 added.')).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'See the records' }),
    ).toHaveAttribute('href', '/collections/study?schema=people')
  })

  it('leaves a column out and cannot go on with none', async () => {
    renderWizard()
    const user = await chooseFile()
    await user.selectOptions(screen.getByLabelText('Where ID goes'), '__skip__')
    await user.selectOptions(
      screen.getByLabelText('Where Age goes'),
      '__skip__',
    )
    expect(screen.getByRole('button', { name: 'Check' })).toBeDisabled()
    expect(
      screen.getAllByText('Choose at least one column to bring in.').length,
    ).toBeGreaterThan(0)
  })

  it('offers to match rows by a column and says what happens', async () => {
    renderWizard()
    const user = await chooseFile()
    await user.selectOptions(
      screen.getByLabelText(
        'A row is a record already saved when this matches',
      ),
      'ID',
    )
    await user.click(screen.getByRole('radio', { name: 'Leave it' }))
    await user.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText("Rows that won't be saved")
    expect(runs[0].body.match_on).toEqual(['id'])
    expect(runs[0].body.if_exists).toBe('skip')
  })

  it('says so when the import stops, and carries on from where it got to', async () => {
    renderWizard()
    const user = await chooseFile()
    await user.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText("Rows that won't be saved")
    failSave = true
    await user.click(screen.getByRole('button', { name: 'Import 2 rows' }))
    await screen.findByText('The connection was lost.')
    expect(screen.getByText(/already in/)).toBeInTheDocument()
    failSave = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await screen.findByText('Done')
    // The same batch of history: one event, however many tries.
    const saves = runs.filter((r) => !r.check)
    expect(new Set(saves.map((r) => r.batch))).toEqual(new Set(['batch1']))
  })

  it('can be tried again when it could not even start', async () => {
    renderWizard()
    const user = await chooseFile()
    await user.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText("Rows that won't be saved")
    failBatch = true
    await user.click(screen.getByRole('button', { name: 'Import 2 rows' }))
    await screen.findByText('The connection was lost.')
    // Nothing is in yet, so nothing is said to be.
    expect(screen.queryByText(/already in/)).not.toBeInTheDocument()
    expect(runs.filter((r) => !r.check)).toEqual([])
    failBatch = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await screen.findByText('Done')
    const saves = runs.filter((r) => !r.check)
    expect(saves.map((r) => r.batch)).toEqual(['batch1'])
  })

  it('asks before the page is left while rows are going in', async () => {
    renderWizard()
    const user = await chooseFile()
    await user.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText("Rows that won't be saved")
    failSave = true
    await user.click(screen.getByRole('button', { name: 'Import 2 rows' }))
    await screen.findByText('The connection was lost.')
    const leaving = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(leaving)
    expect(leaving.defaultPrevented).toBe(true)
    failSave = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await screen.findByText('Done')
    const after = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(after)
    expect(after.defaultPrevented).toBe(false)
  })

  it('shows what is wrong with a file the server cannot read', async () => {
    vi.mocked(fetch).mockImplementation(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://x')
      if (url.pathname === '/api/schemas') return json([])
      return json({ detail: 'There is nothing in this file to bring in.' }, 422)
    })
    renderWizard()
    const user = userEvent.setup()
    await user.upload(
      screen.getByLabelText('Spreadsheet file'),
      new File([''], 'empty.csv'),
    )
    await waitFor(() =>
      expect(
        screen.getByText('There is nothing in this file to bring in.'),
      ).toBeInTheDocument(),
    )
  })

  it('starts a project with nothing in it: a new collection from the file', async () => {
    renderWizard(true)
    const user = await chooseFile()
    expect(filesApi.uploadBatch).toHaveBeenCalledWith(
      expect.anything(),
      expect.anything(),
      undefined,
    )
    expect(screen.getByLabelText('Collection name')).toHaveValue('People')
    await user.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText("Rows that won't be saved")
    expect(runs[0].body.collection).toBe('People')
    expect(runs[0].body.new_collection).toBe(true)
    await user.click(screen.getByRole('button', { name: 'Import 2 rows' }))
    await screen.findByText('Done')
    expect(
      screen.getByRole('link', { name: 'See the records' }),
    ).toHaveAttribute('href', '/collections/People?schema=people')
  })
})

describe('choosing another sheet', () => {
  it('waits for it before a check, so the sheet checked is the one shown', async () => {
    const two = { ...SHEET, sheets: ['One', 'Two'], sheet: 'One' }
    let answer = (_r: Response) => {}
    const others = vi.mocked(fetch).getMockImplementation()!
    let asked = 0
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      const url = new URL(String(input), 'http://x')
      if (url.pathname !== '/api/import/inspect') return others(input, init)
      if (asked++ === 0) return json(two)
      return new Promise<Response>((resolve) => (answer = resolve))
    })
    renderWizard()
    const user = await chooseFile()
    await user.selectOptions(screen.getByLabelText('Sheet'), 'Two')
    expect(screen.getByRole('button', { name: 'Check' })).toBeDisabled()
    expect(screen.getByLabelText('Sheet')).toHaveValue('Two')
    answer(json({ ...two, sheet: 'Two' }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Check' })).toBeEnabled(),
    )
  })
})
