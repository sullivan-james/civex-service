import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ToastProvider } from '../ui'
import { fakeServer, json, volume } from '../files/testSupport'
import { RecordStorageSummary } from './RecordStorageSummary'

afterEach(() => vi.unstubAllGlobals())

const place = (name: string, kind: string, files: number) => ({
  place: name,
  kind,
  files,
  bytes: files * 1024,
  reason: kind === 'unreachable' ? 'It is not plugged in.' : '',
  fix: '',
})

function show(filesHref?: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>
          <RecordStorageSummary
            recordId="enc7"
            name="Encounter 7"
            filesHref={filesHref}
          />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const listing = (summary: unknown[]) => ({
  total: 1,
  summary,
  items: [],
  kinds: [],
})

describe('RecordStorageSummary', () => {
  it('says nothing while every file can be reached', async () => {
    const calls = fakeServer({
      '/api/file-access/files': listing([place('archive', 'drive', 82)]),
    })
    show('?show=files')
    await vi.waitFor(() => expect(calls.length).toBeGreaterThan(0))
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByRole('group')).toBeNull()
  })

  it('is silent for a record with no files, with what it contains', async () => {
    const calls = fakeServer({ '/api/file-access/files': listing([]) })
    show()
    await vi.waitFor(() => expect(calls.length).toBeGreaterThan(0))
    expect(
      screen.queryByRole('group', {
        name: "Where this record's files are stored",
      }),
    ).not.toBeInTheDocument()
  })

  it('says where the files of the record and what it contains are', async () => {
    const calls = fakeServer({
      '/api/file-access/files': listing([
        place('archive', 'drive', 10),
        place('field', 'unreachable', 2),
      ]),
      // A renamed drive is shown by its name, not its key.
      '/api/store/volumes': [{ name: 'archive', label: 'Archive disk' }],
    })
    show('?show=files')

    const note = await screen.findByRole('group', {
      name: "Where this record's files are stored",
    })
    expect(note).toHaveTextContent(
      "12 files here and in what it contains: 10 on Archive disk · 2 on field, which can't be reached",
    )
    expect(
      within(note).getByRole('link', { name: 'Show all files' }),
    ).toHaveAttribute('href', '/?show=files')
    expect(
      calls.find((c) => c.path === '/api/file-access/files')?.body,
    ).toMatchObject({ within: 'enc7' })
  })

  it('moves them onto a drive with the one move dialog', async () => {
    const calls = fakeServer({
      // Shown because one file can't be reached.
      '/api/file-access/files': listing([
        place('field', 'drive', 3),
        place('lost', 'unreachable', 1),
      ]),
      '/api/store/volumes': [volume('field'), volume('archive')],
      '/api/file-access/gather': () =>
        json({
          plan: {
            files: 3,
            bytes: 3072,
            from_server: 0,
            already_there: 0,
            copied: 1,
            repointed: 0,
            freed_bytes: 2048,
          },
        }),
      '/api/remote': { configured: false },
    })
    show()

    await userEvent.click(
      await screen.findByRole('button', { name: 'Change storage drive…' }),
    )
    // One sentence about where they end up, not how (copies kept for others).
    expect(
      await screen.findByText(
        'Moves 3 files (3.0 KB) onto archive, and frees 2.0 KB on other drives.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByText(/stay where they are/)).toBeNull()
    const preview = calls.find((c) => c.path === '/api/file-access/gather')
    expect(preview?.body).toMatchObject({ within: 'enc7', volume: 'archive' })
  })
})
